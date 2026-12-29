using System;
using System.Diagnostics;
using System.Linq;
using System.Windows.Forms;
using System.Drawing;
using System.Threading;
using XiaobaiMemory;

internal static class Tests {
    [System.Runtime.InteropServices.DllImport("user32.dll")]
    static extern bool ShowWindow(IntPtr hwnd,int mode);
    static byte[] data;
    static void Check(bool ok) {
        if (!ok) throw new Exception("Memory check failed");
    }
    [STAThread] public static void Main(string[] args) {
        if (args.Length==1 && args[0]=="fixture") {
            data=new byte[144*1024*1024];
            for(int i=0;i<data.Length;i+=4096) data[i]=1;
            var f=new Form {Text="Memory test", StartPosition=FormStartPosition.Manual,Location=new Point(-9000,-9000), WindowState=FormWindowState.Minimized, ShowInTaskbar=true};
            var timer=new System.Windows.Forms.Timer {Interval=22000};
            timer.Tick+=delegate {f.Close();};
            timer.Start();
            Application.Run(f);
            return;
        }
        var a=new Memory.Sample {pid=1,start=12,name="Fixture",bytes=128*Memory.MB,cpu=0};
        var b=new Memory.Sample {pid=1,start=12,name="Fixture",bytes=128*Memory.MB,cpu=10};
        Check(Memory.Idle(a,b,1100));
        b.start++; Check(!Memory.Idle(a,b,1100)); b.start--;
        b.cpu=100; Check(!Memory.Idle(a,b,1100)); b.cpu=10;
        b.bytes=Memory.MB; Check(!Memory.Idle(a,b,1100));
        Check(Memory.Protected("MuMuNxMain") && Memory.Protected("MAA") && Memory.Protected("XiaobaiArk"));
        Check(Memory.Read().total>0);
        using(var p=Process.Start(new ProcessStartInfo(Application.ExecutablePath,"fixture"){
            UseShellExecute=false,CreateNoWindow=true})) {
            try {
                Thread.Sleep(1400);
                var items=Memory.Candidates().Where(s=>s.pid==p.Id).ToList();
                Check(items.Count==1);
                var hwnd=p.MainWindowHandle;
                Check(hwnd!=IntPtr.Zero);
                ShowWindow(hwnd,4);
                Check(Memory.Trim(items)==0);
                ShowWindow(hwnd,7);
                Thread.Sleep(300);
                long before=items[0].bytes;
                Check(Memory.Trim(items)==1 && !p.HasExited);
                p.Refresh();
                Console.WriteLine("Fixture working set {0} -> {1} KiB",before/1024,p.WorkingSet64/1024);
                Check(p.WorkingSet64<before);
            } finally { if(!p.HasExited) {p.Refresh(); p.CloseMainWindow(); p.WaitForExit(1500);} }
        }
        Application.EnableVisualStyles();
        using(var f=new Window()) {
            f.StartPosition=FormStartPosition.Manual;
            f.Location=new Point(-9000,-9000);
            f.ShowInTaskbar=false;
            f.Show();
            Application.DoEvents();
            if(args.Length==1) {
                using(var bmp=new Bitmap(f.Width,f.Height)) {
                    f.DrawToBitmap(bmp,new Rectangle(Point.Empty,bmp.Size));
                    bmp.Save(args[0]);
                }
            }
        }
        Console.WriteLine("PASS");
    }
}
