import unittest
from unittest.mock import patch
from pathlib import Path
import sys,json,secrets
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import team,vault

class Checks(unittest.TestCase):
    def test_vault(self):
        with patch.object(vault,'TARGET','local-team-test-'+secrets.token_hex(12)):
            key = secrets.token_hex(24)
            try:
                vault.save(key)
                self.assertTrue(vault.read(True))
                self.assertEqual(vault.read(),key)
            finally:
                vault.forget()
            self.assertIsNone(vault.read())
    def test_no_network_on_preview(self):
        with patch.object(team,'api') as request,patch.object(vault,'read') as read:
            team.package('review',team.GOAL,team.SAMPLE)
            request.assert_not_called()
            read.assert_not_called()
    def test_masks(self):
        with self.assertRaises(team.Failure):
            team.package('review','check',{'a.py':'api_key = "sk-'+('0'*25)+'"'})
    def test_packet(self):
        with self.assertRaises(team.Failure):
            team.package('develop','check',{'a.py':'a'*48001})
        with self.assertRaises(team.Failure):
            team.collect([Path(__file__).parent.parent/'connect.pyw'])
    def test_unexpected_edit(self):
        for name,before in [('no.py','<='),('booking.py','<='),('booking.py','not found')]:
            with self.assertRaises(team.Failure):
                team.validate('develop',{'edits':[{'file':name,'old':before,'new':'<'}],'test':'tests'},team.SAMPLE)
    def test_development(self):
        old = team.SAMPLE['booking.py']
        obj = {'edits':[{'file':'booking.py','old':old,'new':old.replace('<=','<')}],'test':'相邻预约不冲突'}
        out = team.validate('develop',obj,team.SAMPLE)
        self.assertIn('+    return a_start < b_end and b_start < a_end',out['proposed_diffs']['booking.py'])
        self.assertEqual(team.SAMPLE['booking.py'],old)
    def test_review(self):
        obj={'findings':[{'file':'booking.py','line':2,'issue':'边界','example':'[0,1) [1,2)','suggestion':'严格小于'}]}
        response={'choices':[{'finish_reason':'stop','message':{'content':json.dumps(obj)}}]}
        with patch.object(team,'api',return_value=response),patch.object(vault,'read',return_value='dummy'):
            self.assertEqual(team.run('review',team.GOAL,team.SAMPLE)['findings'],obj['findings'])
        obj['findings'][0]['line']=3
        with self.assertRaises(team.Failure):
            team.validate('review',obj,team.SAMPLE)
    def test_bad_response(self):
        with patch.object(vault,'read',return_value='dummy'):
            for reply in [{},{'choices':[{'finish_reason':'length'}]},{'choices':[{'finish_reason':'stop','message':{'content':'not json'}}]}]:
                with patch.object(team,'api',return_value=reply),self.assertRaises(team.Failure):
                    team.run('review',team.GOAL,team.SAMPLE)
    def test_redirect_refused(self):
        with patch.object(team.http.client,'HTTPSConnection') as cls:
            c=cls.return_value
            c.getresponse.return_value.status=302
            with self.assertRaises(team.Failure):
                team.verify('sample-not-a-real-key')
            self.assertEqual(c.request.call_count,1)
            self.assertEqual(c.request.call_args.args[:2],('GET','/models'))
    def test_wrong_model(self):
        with patch.object(team,'api',return_value={'data':[{'id':'other'}]}),self.assertRaises(team.Failure):
            team.verify('dummy')
if __name__=='__main__':
    unittest.main()
