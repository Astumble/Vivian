using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows.Forms;
using Microsoft.Web.WebView2.WinForms;
using Microsoft.Web.WebView2.Core;

internal static class WebViewProbe {
    [DllImport("user32.dll")] static extern IntPtr WindowFromPoint(Point point);
    [DllImport("user32.dll")] static extern bool SetProcessDpiAwarenessContext(IntPtr context);
    [STAThread] static int Main(string[] args) {
        SetProcessDpiAwarenessContext(new IntPtr(-4));
        Application.EnableVisualStyles();
        var timer = Stopwatch.StartNew();
        var a = new Form { Text = "VivianAgent · A", StartPosition = FormStartPosition.Manual, Bounds = new Rectangle(60, 100, 320, 240) };
        var b = new Form { Text = "VivianAgent · B", StartPosition = FormStartPosition.Manual, Bounds = new Rectangle(520, 160, 320, 240) };
        var edge = new Form { StartPosition = FormStartPosition.Manual, FormBorderStyle = FormBorderStyle.None, ShowInTaskbar = false, BackColor = Color.SeaGreen, TopMost = true };
        var timeout = new Timer { Interval = 20000 };
        int result = 1;
        timeout.Tick += delegate { File.WriteAllText(Path.Combine(args[0], "timeout.txt"), "WebView2 bootstrap timeout"); a.Close(); };
        a.Shown += async delegate {
          try {
            b.Show(); timeout.Start();
            var env = await CoreWebView2Environment.CreateAsync(null, Path.Combine(args[0], "profile"));
            foreach (var form in new [] {a, b}) {
              var view = new WebView2 { Dock = DockStyle.Fill };
              form.Controls.Add(view);
              await view.EnsureCoreWebView2Async(env);
              view.NavigateToString("<meta charset=utf-8><textarea autofocus>VivianAgent 笔记</textarea>");
            }
            var center = new Point((a.Right + b.Left)/2, a.Top + a.Height/2);
            edge.Bounds = new Rectangle(a.Right, center.Y - 10, b.Left - a.Right, 20);
            edge.Region = new Region(new Rectangle(4, 8, edge.Width - 8, 4)); edge.Show(); edge.Update();
            bool hit = WindowFromPoint(center) == edge.Handle;
            bool pass = WindowFromPoint(new Point(center.X, center.Y + 8)) != edge.Handle;
            File.WriteAllLines(Path.Combine(args[0], "results.txt"), new [] {
              "bootstrap_ms=" + timer.ElapsedMilliseconds, "screens=" + Screen.AllScreens.Length,
              "hit=" + hit, "outside_pass=" + pass, "topmost=" + edge.TopMost,
              "process_bytes=" + Process.GetCurrentProcess().WorkingSet64 });
            result = hit && pass ? 0 : 2;
          } catch(Exception e) { File.WriteAllText(Path.Combine(args[0], "error.txt"), e.ToString()); }
          finally { edge.Close(); b.Close(); a.Close(); }
        };
        Application.Run(a);
        return result;
    }
}

