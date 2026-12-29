// Windows x64, .NET Framework 4.8. No services, elevated privileges or network access.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Win32.SafeHandles;

[assembly: System.Reflection.AssemblyTitle("小白内存助手")]
[assembly: System.Reflection.AssemblyVersion("1.0.0.0")]

namespace XiaobaiMemory {
    internal static class Memory {
        public const long MB = 1048576;
        [StructLayout(LayoutKind.Sequential)]
        internal struct Status {
            public uint length, load;
            public ulong total, available, page, freePage, virtualSize, freeVirtual, extended;
        }
        [DllImport("kernel32")] static extern bool GlobalMemoryStatusEx(ref Status info);
        [DllImport("kernel32")] static extern SafeProcessHandle OpenProcess(uint access, bool inherit, int pid);
        [DllImport("advapi32")] static extern bool OpenProcessToken(SafeProcessHandle p, uint access, out SafeAccessTokenHandle token);
        [DllImport("psapi")] static extern bool EmptyWorkingSet(SafeProcessHandle process);
        [DllImport("user32")] static extern bool IsIconic(IntPtr hwnd);
        [DllImport("user32")] static extern bool IsWindowVisible(IntPtr hwnd);
        [DllImport("user32")] static extern IntPtr GetForegroundWindow();
        [DllImport("user32")] static extern uint GetWindowThreadProcessId(IntPtr hwnd, out int pid);
        delegate bool Visit(IntPtr hwnd, IntPtr data);
        [DllImport("user32")] static extern bool EnumWindows(Visit func, IntPtr data);
        static readonly int self = Process.GetCurrentProcess().Id;
        static readonly int session = Process.GetCurrentProcess().SessionId;
        static readonly SecurityIdentifier owner = WindowsIdentity.GetCurrent().User;
        static readonly string[] reserved = {
            "mumu","nemu","maa","adb","arknights","endfield","xiaobai","ldplayer","dnplayer","nox","bluestacks",
            "hd-player","qemu","vmm","vmware","virtualbox","hyper-v","explorer","shellexperiencehost",
            "startmenuexperiencehost","searchhost","applicationframehost","dwm","taskmgr","systemsettings",
            "securityhealth","msmpeng","sihost","textinputhost","lockapp","winlogon","conhost","obs64"
        };

        public static Status Read() {
            var st = new Status {length=(uint)Marshal.SizeOf(typeof(Status))};
            if (!GlobalMemoryStatusEx(ref st)) throw new InvalidOperationException("无法读取系统内存。");
            return st;
        }
        internal static bool Protected(string name) {
            return String.IsNullOrWhiteSpace(name) || reserved.Any(x => name.StartsWith(x, StringComparison.OrdinalIgnoreCase));
        }
        static bool Mine(SafeProcessHandle h) {
            SafeAccessTokenHandle token;
            if (h.IsInvalid || !OpenProcessToken(h, 8, out token)) return false;
            using (token)
            using (var id = new WindowsIdentity(token.DangerousGetHandle())) return owner.Equals(id.User);
        }
        // A process with even one restored window is not eligible.
        static HashSet<int> Minimized() {
            var visible = new HashSet<int>();
            var blocked = new HashSet<int>();
            int foreground;
            GetWindowThreadProcessId(GetForegroundWindow(), out foreground);
            blocked.Add(foreground);
            blocked.Add(self);
            if (!EnumWindows(delegate(IntPtr w, IntPtr unused) {
                int pid;
                if (IsWindowVisible(w) && GetWindowThreadProcessId(w, out pid)!=0) {
                    visible.Add(pid);
                    if (!IsIconic(w)) blocked.Add(pid);
                }
                return true;
            }, IntPtr.Zero)) return new HashSet<int>();
            visible.ExceptWith(blocked);
            return visible;
        }

        internal sealed class Sample {
            public int pid;
            public string name;
            public long start, bytes;
            public double cpu;
        }
        static Sample Probe(int pid) {
            using (var p = Process.GetProcessById(pid)) {
                if (p.SessionId != session || Protected(p.ProcessName) || p.WorkingSet64 < 96*MB) return null;
                return new Sample {pid=pid, start=p.StartTime.ToFileTimeUtc(), name=p.ProcessName,
                    bytes=p.WorkingSet64, cpu=p.TotalProcessorTime.TotalMilliseconds};
            }
        }
        internal static bool Idle(Sample first, Sample last, double ms) {
            return first!=null && last!=null && first.pid==last.pid && first.start==last.start &&
                first.name==last.name && !Protected(last.name) && ms>=900 && ms<=4000 &&
                last.bytes>=96*MB && last.cpu>=first.cpu && last.cpu-first.cpu < ms*.05;
        }
        static Dictionary<int,Sample> Snapshot() {
            var list = new Dictionary<int,Sample>();
            foreach (var pid in Minimized()) {
                try {
                    using (var h=OpenProcess(0x1000, false, pid)) {
                        if (!Mine(h)) continue;
                        var s=Probe(pid);
                        if (s!=null) list.Add(pid,s);
                    }
                } catch (Exception) { /* Access denied or exited. */ }
            }
            return list;
        }
        public static List<Sample> Candidates() {
            var a=Snapshot();
            var watch=Stopwatch.StartNew();
            System.Threading.Thread.Sleep(1150);
            var b=Snapshot();
            double ms=watch.Elapsed.TotalMilliseconds;
            return b.Values.Where(s=>a.ContainsKey(s.pid) && Idle(a[s.pid],s,ms))
                .OrderByDescending(s=>s.bytes).ToList();
        }

        public static int Trim(List<Sample> wanted) {
            var current=Candidates();
            int count=0;
            foreach (var s in wanted.Take(3)) {
                var sample=current.FirstOrDefault(p=>p.pid==s.pid && p.start==s.start && p.name==s.name);
                if (sample==null) continue;
                try {
                    // Keep the exact process pinned while rechecking identity and window state.
                    using (var h=OpenProcess(0x1000 | 0x100, false, s.pid)) {
                        if (!Mine(h)) continue;
                        var last=Probe(s.pid);
                        if (last==null || last.start!=s.start || last.name!=s.name ||
                            last.cpu-sample.cpu>32 || !Minimized().Contains(s.pid)) continue;
                        if (EmptyWorkingSet(h)) count++;
                    }
                } catch (Exception) { /* A changed or inaccessible process is skipped. */ }
            }
            return count;
        }
    }

    internal sealed class Window : Form {
        readonly Color ink=Color.FromArgb(23,43,62), teal=Color.FromArgb(0,110,99), muted=Color.FromArgb(78,97,117);
        Label value, hint, result, empty;
        ListView list;
        Button scan, trim, smart;
        ProgressBar gauge;
        bool busy;
        DateTime lastRun=DateTime.MinValue;

        T Add<T>(T control,int x,int y,int w,int h) where T:Control {
            control.SetBounds(x,y,w,h);
            Controls.Add(control);
            return control;
        }
        Label TextAt(string title,int x,int y,int w,int h,float size,Color color,bool bold) {
            return Add(new Label {Text=title,TextAlign=ContentAlignment.MiddleLeft,
                ForeColor=color,Font=new Font(Font.FontFamily,size,bold?FontStyle.Bold:FontStyle.Regular)},x,y,w,h);
        }
        Button ActionButton(string title,int x,int y,int w,bool primary,EventHandler handler) {
            var b=Add(new Button {Text=title,ForeColor=primary?Color.White:ink,FlatStyle=FlatStyle.Flat,
                BackColor=primary?teal:Color.FromArgb(228,238,243),Cursor=Cursors.Hand},x,y,w,38);
            b.FlatAppearance.BorderSize=0;
            b.Click+=handler;
            return b;
        }

        public Window() {
            Text="小白内存助手";
            Font=new Font("Microsoft YaHei UI",10f);
            ForeColor=ink;
            BackColor=Color.White;
            FormBorderStyle=FormBorderStyle.FixedSingle;
            MaximizeBox=false;
            StartPosition=FormStartPosition.CenterScreen;
            AutoScaleDimensions=new SizeF(96,96);
            AutoScaleMode=AutoScaleMode.Dpi;
            ClientSize=new Size(530,493);
            TextAt("物理内存",24,15,180,26,11,teal,true);
            value=TextAt("",22,42,484,43,17,ink,true);
            gauge=Add(new ProgressBar(),26,91,478,9);
            hint=TextAt("",23,106,483,31,10,muted,false);
            TextAt("可整理的应用",24,151,182,30,12,ink,true);
            TextAt("已最小化  /  低负载  /  ≥ 96 MB",252,151,260,30,9,muted,false);
            list=Add(new ListView {View=View.Details,CheckBoxes=true,FullRowSelect=true,
                HeaderStyle=ColumnHeaderStyle.Nonclickable,BorderStyle=BorderStyle.FixedSingle,
                HideSelection=false,MultiSelect=false},25,188,480,150);
            list.Columns.Add("  应用",241);
            list.Columns.Add("PID",90);
            list.Columns.Add("工作集",117,HorizontalAlignment.Right);
            empty=TextAt("正在采样…",40,239,440,54,10,muted,false);
            empty.TextAlign=ContentAlignment.MiddleCenter;
            empty.BringToFront();
            result=TextAt("仅整理勾选项，每次最多 3 个。",24,342,482,37,10,teal,false);
            scan=ActionButton("重新扫描",25,390,112,false,delegate { RefreshList(null); });
            smart=ActionButton("智能勾选",147,390,116,false,Choose);
            trim=ActionButton("整理所选",331,390,174,true,Confirm);
            TextAt("不会关闭程序。重新使用时内存可能回升，窗口也可能短暂卡顿。",24,442,487,36,9,muted,false);
            Shown+=delegate { RefreshList(null); };
            var clock=new Timer {Interval=2000};
            clock.Tick+=delegate { if (!busy) Meter(); };
            clock.Start();
            FormClosed+=delegate {clock.Dispose();};
        }
        void Meter() {
            try {
                var st=Memory.Read();
                value.Text=String.Format("{0}% 已用     可用 {1:F1} / {2:F1} GB",st.load,
                    st.available/1073741824.0,st.total/1073741824.0);
                gauge.Value=(int)st.load;
                hint.Text=st.load<80?"内存充足，建议让 Windows 自行管理。":"内存偏紧，优先检查暂时不用的应用。";
            } catch (Exception) { hint.Text="内存读数不可用，请稍后再试。"; }
        }
        async void RefreshList(List<Memory.Sample> selected) {
            if (busy) return;
            busy=true;
            scan.Enabled=smart.Enabled=trim.Enabled=list.Enabled=false;
            list.Items.Clear();
            empty.Visible=true;
            empty.Text=selected==null?"正在检查窗口和 CPU 使用情况…":"正在重新核对进程…";
            Meter();
            try {
                if (selected!=null) {
                    var before=Memory.Read().available;
                    int count=await Task.Run(()=>Memory.Trim(selected));
                    await Task.Delay(750);
                    if (IsDisposed) return;
                    var diff=((long)Memory.Read().available-(long)before)/Memory.MB;
                    result.Text=String.Format("已整理 {0} 个，跳过 {1} 个。系统可用内存变化 {2:+0;-0;0} MB",count,selected.Count-count,diff);
                    if(count>0) lastRun=DateTime.UtcNow;
                } else result.Text="只整理勾选项，每次最多 3 个。跳过小白、MAA 和 MuMu。";
                var items=await Task.Run(()=>Memory.Candidates());
                if (IsDisposed) return;
                foreach (var s in items)
                    list.Items.Add(new ListViewItem(new[]{s.name,s.pid.ToString(),(s.bytes/Memory.MB)+" MB"}){Tag=s});
                empty.Text="没有符合条件的应用，无需整理。";
                empty.Visible=items.Count==0;
                trim.Enabled=smart.Enabled=items.Count>0;
            } catch (Exception) { if(!IsDisposed) empty.Text="扫描未完成，请重试。"; }
            finally {
                busy=false;
                if (!IsDisposed) { scan.Enabled=list.Enabled=true; Meter(); }
            }
        }
        void Choose(object sender,EventArgs e) {
            foreach (ListViewItem row in list.Items) row.Checked=false;
            Memory.Status st;
            try {st=Memory.Read();} catch (Exception) {result.Text="读数不可用，已取消勾选。";return;}
            int count=st.load>=90?3:st.load>=80?1:0;
            foreach(ListViewItem row in list.Items) row.Checked=row.Index<count;
            result.Text=count==0?"内存充足，本次未勾选。":"已按工作集从大到小勾选，整理前请确认。";
        }
        void Confirm(object sender,EventArgs e) {
            if ((DateTime.UtcNow-lastRun).TotalSeconds<60) {result.Text="刚整理过，请至少间隔一分钟。";return;}
            var chosen=list.CheckedItems.Cast<ListViewItem>().Select(r=>(Memory.Sample)r.Tag).ToList();
            if (chosen.Count<1 || chosen.Count>3) { result.Text="请勾选 1 至 3 个应用。";return; }
            if (MessageBox.Show(this,"整理这些进程的工作集？\n\n"+String.Join("\n",chosen.Select(s=>s.name+"  ·  "+s.pid))+
                "\n\n请避开正在下载、渲染或运行任务的应用。","确认整理",MessageBoxButtons.YesNo,
                MessageBoxIcon.Question,MessageBoxDefaultButton.Button2)==DialogResult.Yes) RefreshList(chosen);
        }
        [STAThread] public static void Main() {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new Window());
        }
    }
}
