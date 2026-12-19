using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

internal sealed class ProjectLibrary : Form {
    private const string Host = "vivian-projects.invalid";
    private const string Page = "https://" + Host + "/index.html";
    private readonly string home, registry;
    private readonly WebView2 view = new WebView2 { Dock = DockStyle.Fill };
    private readonly Label status = new Label { Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleCenter,
        Text = "正在打开三维项目库…" };
    private readonly Button alternate = new Button { Dock = DockStyle.Bottom, Height = 36, Text = "从项目列表打开" };
    private readonly System.Windows.Forms.Timer watchdog = new System.Windows.Forms.Timer { Interval = 18000 };
    private List<string> paths;
    private string chosen, bootstrap;
    private bool refreshing;

    public static string Choose(string home) {
        using (var form = new ProjectLibrary(home)) {
            form.ShowDialog();
            return form.chosen;
        }
    }

    private ProjectLibrary(string directory) {
        home = Path.GetFullPath(directory);
        registry = Path.Combine(home, ".m9-tmp", "projects.txt");
        paths = ReadPaths();
        Text = "VivianAgent · 项目档案库";
        StartPosition = FormStartPosition.CenterScreen;
        ClientSize = new Size(1280, 720);
        WindowState = FormWindowState.Maximized;
        Controls.Add(view);
        Controls.Add(status);
        Controls.Add(alternate);
        alternate.Visible = false;
        alternate.Click += delegate { ShowList(); };
        watchdog.Tick += delegate { watchdog.Stop(); alternate.Visible = true; };
        Shown += async delegate {
            try {
                watchdog.Start();
                var folder = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "ProjectUI");
                if (!File.Exists(Path.Combine(folder, "index.html"))) throw new FileNotFoundException("找不到项目库页面。");
                var env = await CoreWebView2Environment.CreateAsync(null, Path.Combine(home, ".m9-tmp", "project-webview"));
                if (IsDisposed) return;
                await view.EnsureCoreWebView2Async(env);
                if (IsDisposed) return;
                var core = view.CoreWebView2;
                core.SetVirtualHostNameToFolderMapping(Host, folder, CoreWebView2HostResourceAccessKind.DenyCors);
                core.Settings.AreDefaultContextMenusEnabled = false;
                core.Settings.AreHostObjectsAllowed = false;
                core.NavigationStarting += (s,e) => { if (!IsPage(e.Uri)) e.Cancel = true; };
                core.NewWindowRequested += (s,e) => { e.Handled = true; };
                core.PermissionRequested += (s,e) => { e.State = CoreWebView2PermissionState.Deny; };
                core.ProcessFailed += (s,e) => Fail("三维项目库的显示进程中断。");
                core.WebMessageReceived += OnMessage;
                core.NavigationCompleted += (s,e) => {
                    if (!e.IsSuccess) Fail("项目库页面加载失败：" + e.WebErrorStatus);
                    else { status.Visible = false; view.Focus(); }
                };
                await Navigate(null);
            } catch (Exception error) { Fail(error.Message); }
        };
        FormClosed += delegate { watchdog.Dispose(); };
    }

    private static bool IsPage(string url) {
        Uri uri;
        return Uri.TryCreate(url, UriKind.Absolute, out uri) && uri.GetLeftPart(UriPartial.Path) == Page;
    }

    private async Task Navigate(string focus) {
        refreshing = true;
        try {
            paths = ReadPaths();
            var core = view.CoreWebView2;
            if (bootstrap != null) core.RemoveScriptToExecuteOnDocumentCreated(bootstrap);
            var data = new { projects = paths.Select((p,i) => new { title = Title(p,i), directory = p, compat = UsesCompatibility(p) }).ToArray(),
                focus = focus == null ? -1 : paths.FindIndex(p => String.Equals(p, focus, StringComparison.OrdinalIgnoreCase)) };
            string json = new JavaScriptSerializer().Serialize(data);
            string encoded = Convert.ToBase64String(Encoding.UTF8.GetBytes(json));
            bootstrap = await core.AddScriptToExecuteOnDocumentCreatedAsync(
                "if(location.origin==='https://" + Host + "'){window.vivianCatalog=JSON.parse(new TextDecoder().decode(Uint8Array.from(atob('" + encoded + "'),c=>c.charCodeAt(0))));}");
            watchdog.Start();
            core.Navigate(Page);
        } finally { refreshing = false; }
    }

    private async void OnMessage(object sender, CoreWebView2WebMessageReceivedEventArgs e) {
        if (!IsPage(e.Source) || refreshing || IsDisposed) return;
        try {
            string msg = e.TryGetWebMessageAsString();
            if (msg == "ready") { watchdog.Stop(); alternate.Visible = false; return; }
            if (msg == "list") { ShowList(); return; }
            if (msg == "add") {
                var path = Browse();
                if (path != null) await Navigate(path);
                return;
            }
            var parts = msg.Split(':');
            int i;
            if (parts.Length != 2 || !Int32.TryParse(parts[1], out i) || i < 0 || i >= paths.Count) return;
            if (parts[0] == "open") SelectPath(paths[i]);
            if (parts[0] == "reset") { File.Delete(ModePath(paths[i])); await Navigate(paths[i]); }
        } catch (Exception error) { Fail(error.Message); }
    }

    private void Fail(string reason) {
        if (IsDisposed) return;
        watchdog.Stop();
        status.Text = "无法显示三维项目库。\r\n" + reason;
        status.Visible = alternate.Visible = true;
    }

    private static string Title(string path, int index) {
        var name = new DirectoryInfo(path).Name;
        return index == 0 ? "默认工作台" : name;
    }

    private void ShowList() {
        using (var dialog = new Form { Text = "打开 VivianAgent 项目", StartPosition = FormStartPosition.CenterParent,
            ClientSize = new Size(560, 320) })
        using (var list = new ListBox { Dock = DockStyle.Fill })
        using (var add = new Button { Text = "添加文件夹", Dock = DockStyle.Bottom })
        using (var open = new Button { Text = "打开", Dock = DockStyle.Bottom }) {
            var items = ReadPaths();
            list.Items.AddRange(items.ToArray());
            list.SelectedIndex = 0;
            open.Click += delegate { if (list.SelectedIndex >= 0) dialog.DialogResult = DialogResult.OK; };
            list.DoubleClick += delegate { open.PerformClick(); };
            add.Click += delegate {
                var p = Browse();
                if (p == null) return;
                if (!list.Items.Contains(p)) list.Items.Add(p);
                list.SelectedItem = p;
            };
            dialog.Controls.Add(list); dialog.Controls.Add(open); dialog.Controls.Add(add);
            dialog.AcceptButton = open;
            if (dialog.ShowDialog(this) == DialogResult.OK) SelectPath((string)list.SelectedItem);
        }
    }

    private void SelectPath(string path) {
        if (path != home && !Directory.Exists(path)) {
            MessageBox.Show(this, "无法访问项目文件夹：" + path, Text);
            return;
        }
        chosen = path;
        Close();
    }

    private List<string> ReadPaths() {
        var result = new List<string> { home };
        if (File.Exists(registry)) foreach (var raw in File.ReadAllLines(registry)) {
            try {
                if (String.IsNullOrWhiteSpace(raw) || !Path.IsPathRooted(raw)) continue;
                var path = Path.GetFullPath(raw);
                if (!result.Contains(path, StringComparer.OrdinalIgnoreCase)) result.Add(path);
            } catch (ArgumentException) { } catch (NotSupportedException) { } catch (IOException) { }
        }
        return result;
    }

    private string Browse() {
        using (var picker = new FolderBrowserDialog { Description = "选择 VivianAgent 项目文件夹" }) {
            if (picker.ShowDialog(this) != DialogResult.OK) return null;
            var path = Path.GetFullPath(picker.SelectedPath);
            using (var mutex = new Mutex(false, @"Local\VivianAgentProjectRegistry")) {
                try { if (!mutex.WaitOne(3000)) throw new IOException("项目列表正在更新，请重试。"); }
                catch (AbandonedMutexException) { }
                try {
                    var entries = ReadPaths();
                    if (!entries.Contains(path, StringComparer.OrdinalIgnoreCase))
                        WriteAtomic(registry, String.Join(Environment.NewLine, entries.Skip(1).Concat(new[] { path })));
                } finally { mutex.ReleaseMutex(); }
            }
            return path;
        }
    }

    public static bool UsesCompatibility(string workspace) {
        try { return File.ReadAllText(ModePath(workspace)).Trim() == "compat"; }
        catch (IOException) { return false; }
        catch (UnauthorizedAccessException) { return false; }
    }

    public static void RememberCompatibility(string workspace) {
        WriteAtomic(ModePath(workspace), "compat");
    }

    private static string ModePath(string workspace) {
        return Path.Combine(workspace, ".m9-tmp", "renderer-mode-v2.txt");
    }

    private static void WriteAtomic(string path, string contents) {
        Directory.CreateDirectory(Path.GetDirectoryName(path));
        string temporary = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try {
            File.WriteAllText(temporary, contents);
            if (File.Exists(path)) File.Replace(temporary, path, null);
            else File.Move(temporary, path);
        } finally { File.Delete(temporary); }
    }
}
