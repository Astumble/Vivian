// Windows GUI entry. Use the private runtime next to this launcher.
using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

[assembly: System.Reflection.AssemblyFileVersion("0.8.3.0")]
class Vivian {
    [STAThread]
    static int Main(string[] args) {
        var root = AppDomain.CurrentDomain.BaseDirectory;
        try {
            if (args.Length > 1) throw new ArgumentException("请指定一张图的目录或 Vivian.flow.json。");
            var info = new ProcessStartInfo(
                Path.Combine(root, ".venv", "Scripts", "python.exe"),
                "-I -B -X utf8 app/desktop.py");
            info.WorkingDirectory = root;
            info.UseShellExecute = false;
            info.CreateNoWindow = true;
            info.EnvironmentVariables["VIVIAN_GUI"] = "1";
            // Never interpolate a project path into the CMD command line.
            info.EnvironmentVariables.Remove("VIVIAN_TARGET_PROJECT");
            if (args.Length == 1) {
                var project = Path.GetFullPath(args[0]);
                if (String.Equals(Path.GetFileName(project), "Vivian.flow.json", StringComparison.OrdinalIgnoreCase))
                    project = Path.GetDirectoryName(project);
                if (project.StartsWith(@"\\") || !File.Exists(Path.Combine(project, "Vivian.flow.json"))
                    || !Directory.Exists(Path.Combine(project, ".fusion-workbench")))
                    throw new ArgumentException("请选择含 Vivian.flow.json 和 .fusion-workbench 的本机完整项目目录。");
                info.EnvironmentVariables["VIVIAN_TARGET_PROJECT"] = project;
            }
            using (var process = Process.Start(info)) {
                process.WaitForExit();
                if (process.ExitCode == 0) return 0;
                MessageBox.Show(process.ExitCode == 20 ? "该流程图已打开，请切换到相应窗口。" :
                  process.ExitCode == 22 ? "项目标记无效或工作区不可用，请检查原项目目录。" :
                  "工作台启动失败。请检查 Python 3.14、uv 和工作区路径。可用 Vivian.cmd 查看启动信息。", "Vivian");
                return process.ExitCode;
            }
        } catch (Exception e) {
            MessageBox.Show(e.Message, "Vivian");
            return 1;
        }
    }
}
