using System;
using System.IO;
using System.Diagnostics;
using System.Windows.Forms;

[assembly: System.Reflection.AssemblyFileVersion("0.1.0.0")]
internal static class Launcher {
    [STAThread]
    static int Main(string[] args) {
        var here = AppDomain.CurrentDomain.BaseDirectory;
        var check = args.Length==1 && args[0]=="--check";
        var python = Path.GetFullPath(Path.Combine(here, @"..\Vivian_0.8.1_20261229_win\.venv\Scripts\pythonw.exe"));
        var script = Path.Combine(here, check ? "smoke.py" : "desktop.py");
        try {
            if(!File.Exists(python) || !File.Exists(script))
                throw new IOException("请将整个 VivianInspector 文件夹与 Vivian_0.8.1_20261229_win 工作版放在同一目录，并保留工作版的 .venv 环境。");
            var info = new ProcessStartInfo(python, "-I -B -X utf8 \"" + script + "\"");
            info.WorkingDirectory = here;
            info.UseShellExecute = false;
            info.CreateNoWindow = true;
            using(var p=Process.Start(info)) {
                p.WaitForExit();
                if (p.ExitCode!=0 && !check)
                    MessageBox.Show("测试台异常退出，错误码 " + p.ExitCode + "。请检查工作版的 Python 和 Qt 环境。","Vivian 测试台");
                return p.ExitCode;
            }
        } catch(Exception ex) {
            if(!check) MessageBox.Show(ex.Message,"Vivian 测试台");
            return 1;
        }
    }
}
