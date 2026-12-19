using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Windows.Forms;

namespace M9PlatformTest
{
    internal static class Program
    {
        [STAThread]
        private static void Main()
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new HostForm());
        }
    }

    internal sealed class HostForm : Form
    {
        private const int HotkeyId = 0x4D39;
        private const int WmHotkey = 0x0312;
        private const uint ModControl = 0x0002;
        private const uint ModShift = 0x0004;
        private readonly List<NoteWindow> _windows = new List<NoteWindow>();
        private readonly string _log = Path.Combine(Application.StartupPath, "platform.log");

        public HostForm()
        {
            Text = "M9 Platform Host";
            FormBorderStyle = FormBorderStyle.None;
            ShowInTaskbar = false;
            Opacity = 0;
            Size = new Size(1, 1);
            StartPosition = FormStartPosition.Manual;
            Location = new Point(-2000, -2000);
            Log("host-created pid=" + Process.GetCurrentProcess().Id);
        }

        protected override void OnLoad(EventArgs e)
        {
            base.OnLoad(e);
            AddNote("M9 笔记 A · 不同内容 A", 100, 100, Color.White);
            AddNote("M9 笔记 B · 不同内容 B", 560, 340, Color.LightYellow);
            Log("initial-windows=2");
        }

        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
            bool ok = Native.RegisterHotKey(Handle, HotkeyId, ModControl | ModShift, (int)Keys.N);
            Log("register-hotkey ctrl+shift+n=" + ok + " error=" + Marshal.GetLastWin32Error());
        }

        protected override void WndProc(ref Message m)
        {
            if (m.Msg == WmHotkey && m.WParam.ToInt32() == HotkeyId)
            {
                Log("hotkey-fired");
                AddNote("M9 快捷键新建笔记 · " + DateTime.Now.ToString("HH:mm:ss"), 260, 220, Color.AliceBlue);
            }
            base.WndProc(ref m);
        }

        protected override void OnFormClosed(FormClosedEventArgs e)
        {
            Native.UnregisterHotKey(Handle, HotkeyId);
            base.OnFormClosed(e);
            Log("host-closed");
        }

        private void AddNote(string text, int x, int y, Color color)
        {
            NoteWindow window = new NoteWindow(this, text, x, y, color);
            _windows.Add(window);
            window.FormClosed += delegate
            {
                _windows.Remove(window);
                Log("note-closed remaining=" + _windows.Count);
                if (_windows.Count == 0) Close();
            };
            window.Show();
        }

        internal void Log(string message)
        {
            try { File.AppendAllText(_log, DateTime.Now.ToString("s") + " " + message + Environment.NewLine, Encoding.UTF8); }
            catch (Exception) { }
        }
    }

    internal sealed class NoteWindow : Form
    {
        private bool _dragging;
        private Point _dragStart;
        private Point _windowStart;
        private bool _resizing;
        private Size _startSize;
        private readonly HostForm _host;

        public NoteWindow(HostForm host, string title, int x, int y, Color color)
        {
            _host = host;
            Text = title;
            FormBorderStyle = FormBorderStyle.None;
            StartPosition = FormStartPosition.Manual;
            Location = new Point(x, y);
            Size = new Size(360, 220);
            MinimumSize = new Size(240, 160);
            Opacity = 0.96;
            TopMost = true;
            BackColor = Color.White;
            try { Icon = new Icon(Path.Combine(Application.StartupPath, "app.ico")); } catch (Exception) { }

            Panel head = new Panel();
            head.Dock = DockStyle.Top;
            head.Height = 30;
            head.BackColor = color == Color.LightYellow ? Color.FromArgb(255, 248, 220) : Color.FromArgb(245, 247, 250);
            head.Cursor = Cursors.SizeAll;
            head.MouseDown += HeadMouseDown;
            head.MouseMove += HeadMouseMove;
            head.MouseUp += delegate { _dragging = false; };
            Controls.Add(head);

            Label label = new Label();
            label.Text = title;
            label.AutoSize = false;
            label.Dock = DockStyle.Fill;
            label.Padding = new Padding(16);
            label.Font = new Font("Segoe UI", 10F);
            label.TextAlign = ContentAlignment.MiddleLeft;
            Controls.Add(label);
            label.BringToFront();

            Button close = new Button();
            close.Text = "×";
            close.Width = 30;
            close.Height = 24;
            close.Left = Width - 38;
            close.Top = 3;
            close.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            close.FlatStyle = FlatStyle.Flat;
            close.FlatAppearance.BorderSize = 0;
            close.Click += delegate { Close(); };
            head.Controls.Add(close);

            Panel grip = new Panel();
            grip.Width = 14;
            grip.Height = 14;
            grip.BackColor = Color.FromArgb(220, 220, 220);
            grip.Anchor = AnchorStyles.Bottom | AnchorStyles.Right;
            grip.Left = Width - 18;
            grip.Top = Height - 18;
            grip.Cursor = Cursors.SizeNWSE;
            grip.MouseDown += delegate(object s, MouseEventArgs e)
            {
                _resizing = true;
                _dragStart = Cursor.Position;
                _startSize = Size;
            };
            grip.MouseMove += delegate(object s, MouseEventArgs e)
            {
                if (!_resizing) return;
                Point now = Cursor.Position;
                Size = new Size(
                    Math.Max(MinimumSize.Width, _startSize.Width + now.X - _dragStart.X),
                    Math.Max(MinimumSize.Height, _startSize.Height + now.Y - _dragStart.Y));
            };
            grip.MouseUp += delegate { _resizing = false; };
            Controls.Add(grip);
            grip.BringToFront();
            _host.Log("note-created title=" + title + " at=" + x + "," + y);
        }

        private void HeadMouseDown(object sender, MouseEventArgs e)
        {
            if (e.Button != MouseButtons.Left) return;
            _dragging = true;
            _dragStart = Cursor.Position;
            _windowStart = Location;
        }

        private void HeadMouseMove(object sender, MouseEventArgs e)
        {
            if (!_dragging) return;
            Point now = Cursor.Position;
            Location = new Point(_windowStart.X + now.X - _dragStart.X, _windowStart.Y + now.Y - _dragStart.Y);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            using (Pen pen = new Pen(Color.FromArgb(210, 214, 220), 1))
            {
                e.Graphics.DrawRectangle(pen, 0, 0, Width - 1, Height - 1);
            }
        }
    }

    internal static class Native
    {
        [DllImport("user32.dll")]
        public static extern bool RegisterHotKey(IntPtr hWnd, int id, uint fsModifiers, int vk);

        [DllImport("user32.dll")]
        public static extern bool UnregisterHotKey(IntPtr hWnd, int id);
    }
}
