using System;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Windows.Forms;
using Microsoft.Win32;

internal static class DesktopSetup {
    private static string Product = "VivianAgent";
    private static string Programs = Environment.GetFolderPath(Environment.SpecialFolder.Programs);
    private static string Root = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", Product);
    private const string Key = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\VivianAgentDesktop";
    private const string RemoveScript = @"$ErrorActionPreference='Stop'
$root = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Programs\VivianAgent'
if ((Resolve-Path -LiteralPath $PSScriptRoot).Path -ne $root) { throw 'Invalid installation directory' }
Get-ChildItem -LiteralPath $root -Directory -Filter 'release-*' | Where-Object { $_.Name -match '^release-[a-f0-9]{32}$' -and (Test-Path -LiteralPath (Join-Path $_.FullName 'VivianAgent.exe')) } | ForEach-Object { Remove-Item -LiteralPath $_.FullName -Recurse -Force }
$link = Join-Path ([Environment]::GetFolderPath('Programs')) 'VivianAgent.lnk'
Remove-Item -LiteralPath $link -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\VivianAgentDesktop' -Force
Remove-Item -LiteralPath $PSCommandPath -Force
";
    [STAThread]
    private static int Main(string[] args) {
        if (args.Length == 2 && args[0] == "--local") {
            try {
                InstallInto(Path.Combine(Path.GetFullPath(args[1]), Product), true);
                return 0;
            } catch (Exception error) {
                using (var log = new StreamWriter(Console.OpenStandardError(), new System.Text.UTF8Encoding(false)))
                    log.WriteLine(error.Message);
                return 1;
            }
        }
        if (args.Length != 0) return 2;
        Application.EnableVisualStyles();
        return ChooseDirectory();
    }

    private static int ChooseDirectory() {
        for (;;) {
            using (var dialog = new FolderBrowserDialog()) {
                dialog.Description = "请选择安装位置。VivianAgent 将安装到所选文件夹的 VivianAgent 子目录。";
                dialog.SelectedPath = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
                if (dialog.ShowDialog() != DialogResult.OK) return 0;
                string root = Path.Combine(dialog.SelectedPath, Product);
                bool local = !string.Equals(root, Root, StringComparison.OrdinalIgnoreCase);
                string folder;
                try {
                    folder = InstallInto(root, local);
                } catch (Exception error) {
                    var again = MessageBox.Show(
                        "此目录未能完成安装。\n" + error.Message + "\n\n是否重新选择目录？",
                        Product, MessageBoxButtons.RetryCancel, MessageBoxIcon.Warning);
                    if (again != DialogResult.Retry) return 1;
                    continue;
                }
                ShowCompletion(root, folder, local);
                return 0;
            }
        }
    }

    private static void ShowCompletion(string root, string folder, bool local) {
        string message = "安装完成。请打开\n" + Path.Combine(root, "start-vivian-agent.cmd");
        if (!local) {
            try {
                Register(folder, Path.Combine(folder, "VivianAgent Launcher.exe"));
                message += "\n\n也可以从开始菜单打开 VivianAgent。";
            } catch (Exception error) {
                message += "\n\nWindows 快捷方式或安装登记未完成。\n" + error.Message;
            }
        }
        MessageBox.Show(message, Product);
    }

    private static string InstallInto(string root, bool local) {
        string release = "release-" + Guid.NewGuid().ToString("N");
        string folder = Path.Combine(root, release);
        bool created = false;
        try {
            using (Stream input = Assembly.GetExecutingAssembly().GetManifestResourceStream("VivianAgent.zip"))
            using (ZipArchive zip = new ZipArchive(input)) {
                CheckPathLengths(folder, zip);
                Directory.CreateDirectory(folder);
                created = true;
                foreach (var item in zip.Entries) {
                    string dest = Path.GetFullPath(Path.Combine(folder, item.FullName));
                    if (!dest.StartsWith(folder + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                        throw new InvalidDataException(item.FullName);
                    if (item.Name.Length == 0) { Directory.CreateDirectory(dest); continue; }
                    Directory.CreateDirectory(Path.GetDirectoryName(dest));
                    item.ExtractToFile(dest);
                }
            }
            string exe = Path.Combine(folder, "VivianAgent.exe");
            if (!File.Exists(exe) || !File.Exists(Path.Combine(folder, "VivianAgent Launcher.exe")))
                throw new InvalidDataException("缺少桌面程序或启动器");
            WriteLauncher(root, release, local);
            return folder;
        } catch {
            if (created) {
                try { Directory.Delete(folder, true); }
                catch (IOException) { }
                catch (UnauthorizedAccessException) { }
            }
            throw;
        }
    }

    private static void CheckPathLengths(string folder, ZipArchive zip) {
        const int maxFilePath = 259;
        const int maxDirectoryPath = 247;
        foreach (var item in zip.Entries) {
            string path = Path.Combine(folder, item.FullName.Replace('/', '\\'));
            int directoryLength = item.Name.Length == 0 ? path.TrimEnd('\\').Length : path.LastIndexOf('\\');
            if (path.Length > maxFilePath || directoryLength > maxDirectoryPath)
                throw new PathTooLongException("安装目录太深。请在路径较短的位置选择文件夹。\n" + folder);
        }
    }

    private static void WriteLauncher(string root, string release, bool local) {
        string launcher = Path.Combine(root, "start-vivian-agent.cmd");
        string pending = Path.Combine(root, release + ".cmd.tmp");
        try {
            string workspace = local ? " --project-home \"%~dp0Workspace\"" : "";
            File.WriteAllText(pending, "@echo off\r\n\"%~dp0" + release +
                "\\VivianAgent Launcher.exe\"" + workspace + " %*\r\n", System.Text.Encoding.ASCII);
            if (File.Exists(launcher)) File.Replace(pending, launcher, null);
            else File.Move(pending, launcher);
        } finally {
            if (File.Exists(pending)) File.Delete(pending);
        }
    }

    private static void Register(string folder, string exe) {
        string remove = Path.Combine(Root, "uninstall.ps1");
        File.WriteAllText(remove, RemoveScript, System.Text.Encoding.UTF8);
        using (RegistryKey k = Registry.CurrentUser.CreateSubKey(Key)) {
            k.SetValue("DisplayName", "VivianAgent 桌面工作台");
            k.SetValue("InstallLocation", folder);
            k.SetValue("DisplayIcon", exe);
            k.SetValue("UninstallString", "powershell.exe -NoProfile -ExecutionPolicy Bypass -File \"" + remove + "\"");
        }
        dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
        dynamic link = shell.CreateShortcut(Path.Combine(Programs, Product + ".lnk"));
        link.TargetPath = exe;
        link.WorkingDirectory = folder;
        link.Save();
    }
}

