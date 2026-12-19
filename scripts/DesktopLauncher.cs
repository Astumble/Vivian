using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Windows.Forms;

internal static class DesktopLauncher {
    private const int StartupDeadlineMs = 12000;

    [STAThread]
    private static int Main(string[] args) {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        try {
            bool browse = args.Length == 0 || args[0] == "--projects";
            if (args.Length != 0 && args[0] == "--projects") args = args.Skip(1).ToArray();
            if (args.Length >= 2 && args[0] == "--project-home") {
                browse = args.Length == 2;
                args[0] = "--workspace";
            }
            if (!browse) return Launch(args, args.Contains("--compat"));
            string home = Workspace(args);
            while (true) {
                string choice = ProjectLibrary.Choose(home);
                if (choice == null) return 0;
                string[] projectArgs = WithWorkspace(args, choice);
                if (ProjectLibrary.UsesCompatibility(choice) && !projectArgs.Contains("--compat"))
                    projectArgs = projectArgs.Concat(new[] { "--compat" }).ToArray();
                if (Launch(projectArgs, projectArgs.Contains("--compat")) == 0) return 0;
            }
        } catch (Exception error) {
            MessageBox.Show(error.Message, "VivianAgent 启动失败", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 2;
        }
    }

    private static int Launch(string[] args, bool compatibility) {
        string folder = AppDomain.CurrentDomain.BaseDirectory;
        string workspace = Workspace(args);
        string session = Path.Combine(workspace, ".m9-tmp", "start-" + Guid.NewGuid().ToString("N"));
        string ready = Path.Combine(session, "qt-page-ready");
        string failed = Path.Combine(session, "qt-page-failed");
        bool rememberCompatibility = false;
        Directory.CreateDirectory(session);
        try {
            while (true) {
                var info = new ProcessStartInfo {
                    FileName = Path.Combine(folder, "VivianAgent.exe"),
                    // Keep the same current directory so relative CLI arguments keep their meaning.
                    Arguments = String.Join(" ", args.Select(Quote).ToArray()),
                    UseShellExecute = false
                };
                info.EnvironmentVariables["M9_QT_READY_PATH"] = Path.Combine(session, "qt-shell-ready");
                info.EnvironmentVariables["FUSION_EXTERNAL_RECOVERY"] = "1";
                using (Process child = Process.Start(info)) {
                    while (true) {
                        WaitForStartup(child, ready, failed);
                        if (File.Exists(ready)) {
                            if (rememberCompatibility) SaveMode(workspace);
                            return 0;
                        }
                        if (child.HasExited && !File.Exists(failed)) {
                            if (child.ExitCode == 20) return ActivateWorkspace(workspace);
                            if (child.ExitCode == 21) {
                                MessageBox.Show("无法建立工作区锁，请检查目录的写入权限。\r\n" + workspace,
                                    "VivianAgent 工作区不可写", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                                return 1;
                            }
                        }
                        bool remember;
                        DialogResult choice = ChooseRecovery(compatibility, StartupProblem(child, failed), out remember);
                        if (File.Exists(ready)) return 0;
                        if (choice == DialogResult.Retry && !child.HasExited && !File.Exists(failed)) continue;
                        if (!StopStartup(child, ready)) return 0;
                        if (choice == DialogResult.Cancel) return 2;
                        if (choice == DialogResult.Yes) {
                            compatibility = true;
                            rememberCompatibility = remember;
                            args = args.Concat(new[] { "--compat" }).ToArray();
                        }
                        break;
                    }
                }
                File.Delete(failed);
            }
        } finally {
            foreach (string marker in new[] { ready, failed, Path.Combine(session, "qt-shell-ready") }) {
                try { File.Delete(marker); } catch (IOException) { } catch (UnauthorizedAccessException) { }
            }
            try { Directory.Delete(session); } catch (IOException) { } catch (UnauthorizedAccessException) { }
        }
    }

    private static void WaitForStartup(Process child, string ready, string failed) {
        var elapsed = Stopwatch.StartNew();
        while (elapsed.ElapsedMilliseconds < StartupDeadlineMs) {
            if (File.Exists(ready) || File.Exists(failed) || child.WaitForExit(120)) return;
        }
    }

    private static bool StopStartup(Process child, string ready) {
        if (child.HasExited) return true;
        if (File.Exists(ready)) return false;
        if (child.CloseMainWindow() && child.WaitForExit(1500)) return true;
        if (File.Exists(ready)) return false;
        if (!child.HasExited) {
            try { child.Kill(); }
            catch (InvalidOperationException) { if (!child.HasExited) throw; }
        }
        if (!child.WaitForExit(5000)) throw new IOException("上一个启动进程仍在退出。");
        return true;
    }

    private static void SaveMode(string workspace) {
        try { ProjectLibrary.RememberCompatibility(workspace); }
        catch (Exception error) {
            if (!(error is IOException || error is UnauthorizedAccessException)) throw;
            MessageBox.Show("已打开工作台。无法保存该项目的启动模式。", "VivianAgent", MessageBoxButtons.OK, MessageBoxIcon.Information);
        }
    }

    private static string StartupProblem(Process child, string failed) {
        if (File.Exists(failed)) return "工作台页面加载失败。请重试，或检查项目下的 native_app\\.runtime\\pyside-shell.log。";
        if (child.HasExited) return "工作台在页面就绪前退出（退出码 " + child.ExitCode + "）。";
        return null;
    }

    private static DialogResult ChooseRecovery(bool compatibility, string problem, out bool remember) {
        using (var dialog = new Form())
        using (var icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath)) {
            dialog.Text = "VivianAgent 启动恢复";
            dialog.StartPosition = FormStartPosition.CenterScreen;
            dialog.FormBorderStyle = FormBorderStyle.FixedDialog;
            dialog.MinimizeBox = dialog.MaximizeBox = false;
            dialog.AutoScaleDimensions = new SizeF(96, 96);
            dialog.AutoScaleMode = AutoScaleMode.Dpi;
            dialog.AutoSize = true;
            dialog.AutoSizeMode = AutoSizeMode.GrowAndShrink;
            dialog.TopMost = true;
            dialog.Icon = icon;
            var layout = new TableLayoutPanel {
                AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, ColumnCount = 1,
                Padding = new Padding(18), Dock = DockStyle.Fill
            };
            var message = new Label {
                AutoSize = true, MaximumSize = new Size(440, 0), Margin = new Padding(4, 4, 4, 12),
                Text = (problem ?? "工作台仍在启动，可继续等待。") + (compatibility ? "" :
                    "\r\n\r\n兼容模式使用单进程显示本机工作台，并关闭 Chromium 渲染沙箱。")
            };
            layout.Controls.Add(message);
            var preference = new CheckBox { AutoSize = true, Text = "记住这个项目的兼容模式" };
            if (!compatibility) layout.Controls.Add(preference);
            var buttons = new FlowLayoutPanel {
                AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, WrapContents = false,
                Margin = new Padding(0, 12, 0, 0), Anchor = AnchorStyles.Right
            };
            dialog.AcceptButton = AddButton(buttons, problem == null ? "继续等待" : "重试", DialogResult.Retry);
            if (!compatibility) AddButton(buttons, "以兼容模式打开", DialogResult.Yes);
            dialog.CancelButton = AddButton(buttons, "关闭", DialogResult.Cancel);
            layout.Controls.Add(buttons);
            dialog.Controls.Add(layout);
            dialog.ActiveControl = dialog.AcceptButton as Control;
            DialogResult choice = dialog.ShowDialog();
            remember = preference.Checked;
            return choice;
        }
    }

    private static Button AddButton(Control parent, string text, DialogResult result) {
        var button = new Button {
            Text = text, DialogResult = result, AutoSize = true, MinimumSize = new Size(94, 32),
            Padding = new Padding(10, 4, 10, 4), Margin = new Padding(4)
        };
        parent.Controls.Add(button);
        return button;
    }

    private static string Workspace(string[] args) {
        string path = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "VivianAgent", "Workspace");
        for (int i = 0; i < args.Length; i++) {
            if (args[i] == "--") break;
            if (args[i] == "--workspace" && i + 1 < args.Length) path = args[++i];
            else if (args[i].StartsWith("--workspace=", StringComparison.Ordinal)) path = args[i].Substring(12);
        }
        return Path.GetFullPath(path);
    }

    private static string[] WithWorkspace(string[] args, string workspace) {
        var launch = new List<string> { "--workspace", workspace };
        for (int i = 0; i < args.Length; i++) {
            if (args[i] == "--") {
                launch.AddRange(args.Skip(i));
                break;
            }
            if (args[i] == "--workspace" && i + 1 < args.Length) i++;
            else if (!args[i].StartsWith("--workspace=", StringComparison.Ordinal)) launch.Add(args[i]);
        }
        return launch.ToArray();
    }

    private delegate bool WindowVisitor(IntPtr handle, IntPtr data);
    [DllImport("user32.dll")] private static extern bool EnumWindows(WindowVisitor callback, IntPtr data);
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int GetWindowText(IntPtr hwnd, StringBuilder text, int size);
    [DllImport("user32.dll")] private static extern bool IsIconic(IntPtr hwnd);
    [DllImport("user32.dll")] private static extern bool ShowWindowAsync(IntPtr hwnd, int mode);
    [DllImport("user32.dll")] private static extern bool SetForegroundWindow(IntPtr hwnd);

    // Called only when the child could not acquire QLockFile. Never remove a live lock.
    private static int WorkspaceOwner(string workspace) {
        try {
            using (var file = new FileStream(Path.Combine(workspace, ".desktop.lock"), FileMode.Open,
                    FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
            using (var reader = new StreamReader(file)) {
                int pid;
                if (!Int32.TryParse(reader.ReadLine(), out pid) || pid <= 0) return 0;
                using (var owner = Process.GetProcessById(pid)) {
                    if (!owner.HasExited && String.Equals(owner.ProcessName, "VivianAgent",
                            StringComparison.OrdinalIgnoreCase)) return pid;
                }
            }
        } catch (IOException) { }
          catch (UnauthorizedAccessException) { }
          catch (ArgumentException) { }
          catch (InvalidOperationException) { }
          catch (System.ComponentModel.Win32Exception) { }
        return 0;
    }

    private static int ActivateWorkspace(string workspace) {
        // A second double click can arrive while the first process is still loading Qt.
        var elapsed = Stopwatch.StartNew();
        do {
            int pid = WorkspaceOwner(workspace);
            IntPtr main = IntPtr.Zero;
            if (pid > 0) EnumWindows(delegate(IntPtr handle, IntPtr data) {
                uint owner;
                GetWindowThreadProcessId(handle, out owner);
                if (owner != pid) return true;
                var title = new StringBuilder(100);
                GetWindowText(handle, title, title.Capacity);
                if (title.ToString() != "VivianAgent 工作台") return true;
                main = handle;
                return false;
            }, IntPtr.Zero);
            if (main != IntPtr.Zero) {
                if (IsIconic(main)) ShowWindowAsync(main, 9);
                SetForegroundWindow(main);
                return 0;
            }
            System.Threading.Thread.Sleep(120);
        } while (elapsed.ElapsedMilliseconds < 5000);
        MessageBox.Show("工作区已被占用。请切换到已打开的工作台，或等它退出后重试。\r\n" + workspace,
            "VivianAgent 工作区正在使用", MessageBoxButtons.OK, MessageBoxIcon.Information);
        return 1;
    }

    private static string Quote(string value) {
        var argument = new StringBuilder("\"");
        int slashes = 0;
        foreach (char ch in value) {
            if (ch == '\\') { slashes++; continue; }
            argument.Append('\\', ch == '"' ? 2 * slashes + 1 : slashes);
            argument.Append(ch);
            slashes = 0;
        }
        return argument.Append('\\', 2 * slashes).Append('"').ToString();
    }
}
