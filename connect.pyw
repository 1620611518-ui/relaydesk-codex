import sys
sys.dont_write_bytecode = True
import ctypes, tkinter as tk
from tkinter import messagebox
from queue import Queue, Empty
from threading import Thread
import team, vault

def main():
    ctypes.windll.user32.SetProcessDPIAware()
    w = tk.Tk()
    w.title('Codex × DeepSeek  |  本机连接')
    w.resizable(False,False)
    navy,muted,accent,white = '#152e3a','#496272','#006b5e','#ffffff'
    w.configure(bg=white)
    font = ('Microsoft YaHei UI',10)
    w.option_add('*Font',font)
    body = tk.Frame(w,bg=white,padx=28,pady=24)
    body.pack()
    def label(s,size=10,bold=False,color=navy,top=0):
        item = tk.Label(body,text=s,fg=color,bg=white,anchor='w',justify='left',font=(font[0],size,'bold' if bold else 'normal'))
        item.pack(fill='x',pady=(top,0))
        return item
    label('CODEX    /    DEEPSEEK',9,True,accent)
    label('连接你的 DeepSeek API',17,True,top=6)
    label('密钥只发往 api.deepseek.com，验证时仅查询模型列表。',color=muted,top=6)
    label('验证通过后保存到当前用户的 Windows 凭据管理器。',color=muted)
    label('官方 API Key',10,True,top=18)
    field = tk.Entry(body,show='●',font=('Consolas',12),width=46,relief='solid',borderwidth=1,fg=navy,exportselection=False)
    field.pack(fill='x',ipady=7,pady=(6,10))
    for seq in ('<<Copy>>','<<Cut>>','<Button-3>'):
        field.bind(seq,lambda e:'break')
    row = tk.Frame(body,bg=white)
    row.pack(fill='x')
    def button(parent,s,cb,primary=False):
        return tk.Button(parent,text=s,command=cb,bg=accent if primary else '#edf3f5',fg=white if primary else navy,
                         relief='flat',cursor='hand2',padx=14,pady=7)
    q = Queue()
    def worker(key,mode):
        try:
            if mode=='save':
                team.verify(key)
                vault.save(key)
                q.put(('已验证并保存。可以运行示例审查。',None))
            else:
                r = team.run('review',team.GOAL,team.SAMPLE)
                text = '\n\n'.join(f"{i['file']} 第 {i['line']} 行\n{i['issue']}\n{i['example']}\n{i['suggestion']}" for i in r['findings'])
                q.put(('已收到 DeepSeek 审查结果。',text or '模型没有报告问题。'))
        except team.Failure as e:
            q.put((str(e),None))
        except Exception:
            q.put(('操作失败，请检查网络和凭据管理器。',None))
    def busy(flag):
        for item in (field,save,remove,demo):
            item.configure(state='disabled' if flag else 'normal')
    def poll():
        try:
            result,report = q.get_nowait()
        except Empty:
            w.after(120,poll)
            return
        busy(False)
        status.config(text=result)
        if report:
            messagebox.showinfo('DeepSeek  ·  示例审查',report[:1600],parent=w)
    def start(mode):
        key = field.get().strip()
        if mode=='save' and not key:
            status.config(text='请先输入官方 API Key。')
            return
        if mode=='demo' and key:
            status.config(text='请先验证并保存，或清空输入框后使用已保存的密钥。')
            return
        if mode=='save' and vault.read(True) and not messagebox.askyesno('更新密钥','验证通过后替换本工具保存的密钥？',parent=w):
            return
        field.delete(0,'end')
        busy(True)
        status.config(text='正在查询模型列表…' if mode=='save' else '正在等待审查结果…')
        Thread(target=worker,args=(key,mode),daemon=True).start()
        w.after(120,poll)
    def forget():
        if messagebox.askyesno('移除本机密钥','只删除本工具保存的凭据，不会注销官方密钥。',parent=w):
            field.delete(0,'end')
            vault.forget()
            status.config(text='本机凭据已移除。')
    save = button(row,'验证并保存',lambda:start('save'),True)
    save.pack(side='left')
    remove = button(row,'移除本机密钥',forget)
    remove.pack(side='right')
    status = label('已保存本机凭据。' if vault.read(True) else '尚未保存密钥。',10,True,accent,14)
    tk.Frame(body,height=1,bg='#d7e3e8').pack(fill='x',pady=18)
    label('试跑一次代码审查',12,True)
    label('仅发送下方虚构的预约函数和区间要求，按 API 用量计费。',color=muted,top=5)
    code = label(team.SAMPLE['booking.py'].strip(),top=10)
    code.config(font=('Consolas',10),bg='#f1f6f7',padx=10,pady=9)
    demo = button(body,'用已保存的密钥审查示例',lambda:start('demo'))
    demo.pack(anchor='w',pady=(14,0))
    w.report_callback_exception = lambda *args: status.config(text='操作失败，请检查 Windows 凭据管理器。')
    w.update_idletasks()
    w.geometry('+%d+%d'%(max(0,(w.winfo_screenwidth()-w.winfo_width())//2),max(0,(w.winfo_screenheight()-w.winfo_height())//2)))
    field.focus_set()
    if '--self-test' in sys.argv:
        w.withdraw()
        assert field.cget('show')=='●'
        w.after(10,w.destroy)
    w.mainloop()

if __name__=='__main__':
    main()
