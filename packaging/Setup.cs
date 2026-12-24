// OSP 2 installer. Compiled with the C# compiler that ships with Windows, no other tools needed.
// With the "payload" resource this is the installer. Without it, the same program is the uninstaller.
// Switches: /S silent, /D=folder (last), /uninstall
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("OSP 2 Setup")]
[assembly: AssemblyProduct("OSP 2")]

static class Setup {
    const string Name = "OSP 2", Key = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\OSP2";
    static readonly Assembly Me = Assembly.GetExecutingAssembly();
    public static bool HasPayload { get { return Me.GetManifestResourceNames().Contains("payload"); } }
    public static string DefaultDir {
        get {
            using (var k = Registry.CurrentUser.OpenSubKey(Key)) {
                var old = k == null ? null : k.GetValue("InstallLocation") as string;
                if (!string.IsNullOrEmpty(old) && Directory.Exists(old)) return old;
            }
            return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", Name);
        }
    }
    static string Menu { get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), Name + ".lnk"); } }
    static string Desk { get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), Name + ".lnk"); } }
    // The cable is VB-CABLE by VB-Audio. It is not in this installer: OSP gets it from VB-Audio afterwards and opens their own setup.
    public static bool HasCable { get { using (var k = Registry.LocalMachine.OpenSubKey(@"SYSTEM\CurrentControlSet\Services\VBAudioVACMME")) return k != null; } }
    public static string Exe(string dir) { return Path.Combine(dir, "app", "OSP2.exe"); }

    [STAThread]
    static int Main(string[] args) {
        bool silent = args.Any(a => a.Equals("/S", StringComparison.OrdinalIgnoreCase));
        string dir = null, line = Environment.CommandLine;
        int d = line.IndexOf("/D=", StringComparison.OrdinalIgnoreCase);
        if (d >= 0) dir = line.Substring(d + 3).Trim().Trim('"');
        Application.EnableVisualStyles();
        try {
            if (!HasPayload || args.Contains("/uninstall")) return Uninstall(dir, silent);
            if (silent) {
                dir = dir ?? DefaultDir;
                bool run = args.Contains("/run"); // an update that OSP started: open it again, whatever happened
                try { Install(dir, false, null); }
                catch (Exception e) { if (!run) throw; MessageBox.Show("The update did not work, so nothing was changed.\n\n" + e.Message, Name, MessageBoxButtons.OK, MessageBoxIcon.Warning); }
                if (run && File.Exists(Exe(dir))) Process.Start(new ProcessStartInfo(Exe(dir), "--updated") { UseShellExecute = true, WorkingDirectory = dir });
                return 0;
            }
            Application.Run(new Window(dir ?? DefaultDir));
            return 0;
        } catch (Exception e) {
            Console.Error.WriteLine(e.Message);
            if (!silent) MessageBox.Show(e.Message, Name, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }

    static void CloseRunning(string dir) {
        foreach (var p in Process.GetProcessesByName("OSP2")) {
            try {
                if (!string.Equals(p.MainModule.FileName, Exe(dir), StringComparison.OrdinalIgnoreCase)) continue;
                EventWaitHandle quit; // it may be hidden near the clock. Before 3.3.1 there is only the window
                if (EventWaitHandle.TryOpenExisting(@"Local\OSP2-quit", out quit)) quit.Set(); else p.CloseMainWindow(); // lets it save first
                if (!p.WaitForExit(12000)) { p.Kill(); p.WaitForExit(3000); }
            } catch (System.ComponentModel.Win32Exception) { } catch (InvalidOperationException) { }
        }
    }

    static void Retry(Action a) { // virus scanners briefly lock new files
        for (int i = 0; ; i++) {
            try { a(); return; }
            catch (IOException) { if (i >= 120) throw; } catch (UnauthorizedAccessException) { if (i >= 120) throw; }
            Thread.Sleep(250);
        }
    }

    public static void Install(string dir, bool desktop, Action<int> progress) {
        dir = Path.GetFullPath(dir);
        string app = Path.Combine(dir, "app"), fresh = Path.Combine(dir, "app.new"), old = Path.Combine(dir, "app.old");
        Directory.CreateDirectory(dir);
        CloseRunning(dir);
        if (Directory.Exists(fresh)) Directory.Delete(fresh, true);
        if (Directory.Exists(old)) Retry(() => Directory.Delete(old, true));
        // Update: unpack next to the old version and swap at the end, so a failed update never breaks a working install.
        // First install: unpack straight into place, because a virus scanner can hold a new folder and block renaming it.
        bool update = Directory.Exists(app);
        if (!update) fresh = app;
        using (var s = Me.GetManifestResourceStream("payload"))
        using (var z = new ZipArchive(s, ZipArchiveMode.Read)) {
            long total = z.Entries.Sum(e => e.Length), done = 0;
            string rootPath = fresh + Path.DirectorySeparatorChar;
            foreach (var e in z.Entries) {
                if (e.FullName.EndsWith("/")) continue;
                string to = Path.GetFullPath(Path.Combine(fresh, e.FullName));
                if (!to.StartsWith(rootPath, StringComparison.OrdinalIgnoreCase)) throw new IOException("The installer is damaged. Download it again.");
                Directory.CreateDirectory(Path.GetDirectoryName(to));
                e.ExtractToFile(to, true);
                done += e.Length;
                if (progress != null) progress((int)(done * 100 / Math.Max(1, total)));
            }
        }
        if (update) {
            Retry(() => Directory.Move(app, old));
            try { Retry(() => Directory.Move(fresh, app)); } catch { Retry(() => Directory.Move(old, app)); throw; }
        }
        if (Directory.Exists(old)) try { Directory.Delete(old, true); } catch (IOException) { } catch (UnauthorizedAccessException) { }
        string un = Path.Combine(dir, "Uninstall.exe");
        File.Copy(Path.Combine(app, "Uninstall.exe"), un, true);
        Link(Menu, Exe(dir));
        if (desktop) Link(Desk, Exe(dir));
        using (var k = Registry.CurrentUser.CreateSubKey(Key)) {
            k.SetValue("DisplayName", Name); k.SetValue("DisplayVersion", Version.Now); k.SetValue("Publisher", "OpiSoundTab");
            k.SetValue("DisplayIcon", Exe(dir)); k.SetValue("InstallLocation", dir);
            k.SetValue("UninstallString", "\"" + un + "\""); k.SetValue("QuietUninstallString", "\"" + un + "\" /S");
            k.SetValue("NoModify", 1); k.SetValue("NoRepair", 1);
            k.SetValue("EstimatedSize", (int)(new DirectoryInfo(app).GetFiles("*", SearchOption.AllDirectories).Sum(f => f.Length) / 1024));
        }
    }

    static void Link(string at, string target) {
        dynamic sh = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
        dynamic l = sh.CreateShortcut(at);
        l.TargetPath = target; l.WorkingDirectory = Path.GetDirectoryName(target); l.Description = "Soundboard, voice studio and mixer";
        l.Save();
    }

    static int Uninstall(string dir, bool silent) {
        string self = Me.Location;
        if (dir == null) { // run from a copy, because a program cannot delete itself
            dir = Path.GetDirectoryName(self);
            if (!File.Exists(Exe(dir))) dir = DefaultDir;
            if (!silent && MessageBox.Show("Remove OSP 2 from this computer?\n\nYour sounds, hotkeys and recordings stay in the .osp2 folder.", Name, MessageBoxButtons.OKCancel) != DialogResult.OK) return 2;
            string copy = Path.Combine(Path.GetTempPath(), "OSP2-uninstall-" + Guid.NewGuid().ToString("N") + ".exe");
            File.Copy(self, copy);
            Process.Start(new ProcessStartInfo(copy, "/uninstall " + (silent ? "/S " : "") + "/D=" + dir) { UseShellExecute = false, WorkingDirectory = Path.GetTempPath() });
            return 0;
        }
        if (!File.Exists(Exe(dir))) throw new IOException("OSP 2 was not found in " + dir);
        CloseRunning(dir);
        Thread.Sleep(400);
        foreach (var n in new[] { "app", "app.new", "app.old" }) { // only our own folders, never the whole directory
            string p = Path.Combine(dir, n);
            if (Directory.Exists(p)) Retry(() => Directory.Delete(p, true));
        }
        Retry(() => File.Delete(Path.Combine(dir, "Uninstall.exe")));
        File.Delete(Path.Combine(dir, "no-startup"));
        if (!Directory.EnumerateFileSystemEntries(dir).Any()) try { Directory.Delete(dir); } catch (IOException) { }
        foreach (var l in new[] { Menu, Desk }) if (File.Exists(l)) File.Delete(l);
        using (var run = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Run", true)) { // only when it starts this copy
            var line = run == null ? null : run.GetValue(Name) as string;
            if (line != null && line.IndexOf(Exe(dir), StringComparison.OrdinalIgnoreCase) >= 0) run.DeleteValue(Name, false);
        }
        Registry.CurrentUser.DeleteSubKeyTree(Key, false);
        if (!silent) MessageBox.Show("OSP 2 was removed.", Name);
        Process.Start(new ProcessStartInfo("cmd.exe", "/c ping -n 3 127.0.0.1 >nul & del \"" + self + "\"") { CreateNoWindow = true, UseShellExecute = false });
        return 0;
    }
}

class Window : Form {
    readonly string dir;
    readonly Button go = new Button();
    readonly CheckBox desk = new CheckBox(), cable = new CheckBox(), auto = new CheckBox();
    readonly Label by = new Label();
    readonly System.Windows.Forms.Timer clock = new System.Windows.Forms.Timer();
    float angle, shown;
    int target;
    bool busy, done;
    string text = "Soundboard, voice studio and mixer";

    public Window(string d) {
        dir = d;
        Text = "OSP 2 Setup"; ClientSize = new Size(560, 346); FormBorderStyle = FormBorderStyle.FixedSingle; MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen; DoubleBuffered = true; BackColor = Color.FromArgb(228, 231, 236);
        Font = new Font("Bahnschrift", 10f); AutoScaleMode = AutoScaleMode.None;
        Icon = Icon.ExtractAssociatedIcon(Assembly.GetExecutingAssembly().Location);
        go.Text = "Install"; go.SetBounds(368, 268, 168, 44); go.FlatStyle = FlatStyle.Flat; go.FlatAppearance.BorderSize = 0;
        go.BackColor = Color.FromArgb(207, 47, 8); go.ForeColor = Color.White; go.Font = new Font("Bahnschrift", 13f); go.Click += Click_;
        desk.Text = "Desktop shortcut"; desk.Checked = true; desk.SetBounds(24, 240, 320, 26);
        auto.Text = "Start with Windows, next to the clock"; auto.Checked = true; auto.SetBounds(24, 266, 320, 26);
        if (!File.Exists(Setup.Exe(dir))) Controls.Add(auto); // an update keeps what was chosen before
        cable.Text = "Add a virtual cable, so others can hear OSP"; cable.Checked = true; cable.SetBounds(24, 292, 330, 26);
        by.Text = "VB-CABLE by VB-Audio, donationware, www.vb-cable.com"; by.Font = new Font("Bahnschrift", 8.5f); by.ForeColor = Color.FromArgb(74, 82, 98); by.SetBounds(41, 318, 320, 18);
        Controls.Add(go); Controls.Add(desk);
        if (Setup.HasCable) { cable.Checked = false; desk.SetBounds(24, 254, 320, 26); auto.SetBounds(24, 282, 320, 26); } else { Controls.Add(cable); Controls.Add(by); } AcceptButton = go;
        clock.Interval = 16; clock.Tick += (s, e) => { if (busy || done) angle += busy ? 9 : 2; else angle += 1; shown += (target - shown) * .15f; Invalidate(new Rectangle(0, 0, 560, 245)); };
        clock.Start();
        FormClosing += (s, e) => { if (busy) e.Cancel = true; };
    }

    void Click_(object s, EventArgs e) {
        if (done) { Process.Start(new ProcessStartInfo(Setup.Exe(dir), cable.Checked ? "--add-cable" : "") { UseShellExecute = true }); Close(); return; }
        busy = true; go.Enabled = false; desk.Enabled = false; cable.Enabled = false; auto.Enabled = false; text = "Installing";
        bool link = desk.Checked, quiet = Controls.Contains(auto) && !auto.Checked;
        new Thread(() => {
            string error = null;
            try { Setup.Install(dir, link, p => target = p); if (quiet) File.WriteAllText(Path.Combine(dir, "no-startup"), ""); } catch (Exception x) { error = x.Message; }
            BeginInvoke((Action)(() => {
                busy = false; go.Enabled = true;
                if (error != null) { text = "Not installed"; target = 0; go.Text = "Try again"; MessageBox.Show(this, error, "OSP 2", MessageBoxButtons.OK, MessageBoxIcon.Error); return; }
                done = true; target = 100; text = "Installed. Have fun!"; go.Text = "Open OSP 2"; go.Focus();
            }));
        }) { IsBackground = true }.Start();
    }

    protected override void OnPaint(PaintEventArgs e) {
        var g = e.Graphics; g.SmoothingMode = SmoothingMode.AntiAlias; g.TextRenderingHint = System.Drawing.Text.TextRenderingHint.ClearTypeGridFit;
        var lcd = Color.FromArgb(22, 31, 61); var lit = Color.FromArgb(146, 230, 255);
        using (var b = new SolidBrush(lcd)) g.FillRectangle(b, 24, 24, 512, 204);
        // the disc
        var c = new PointF(130, 126); float r = 78;
        Color[] cs = { Color.FromArgb(207, 214, 226), Color.FromArgb(159, 212, 234), Color.FromArgb(216, 197, 238), Color.FromArgb(242, 228, 192), Color.FromArgb(166, 224, 212), Color.FromArgb(230, 196, 220) };
        for (int i = 0; i < 72; i++) {
            float t = i / 72f * cs.Length; Color a = cs[(int)t % cs.Length], z = cs[((int)t + 1) % cs.Length]; float f = t - (int)t;
            using (var b = new SolidBrush(Color.FromArgb((int)(a.R + (z.R - a.R) * f), (int)(a.G + (z.G - a.G) * f), (int)(a.B + (z.B - a.B) * f)))) g.FillPie(b, c.X - r, c.Y - r, r * 2, r * 2, angle + i * 5, 5.6f);
        }
        using (var b = new SolidBrush(Color.FromArgb(217, 221, 229))) g.FillEllipse(b, c.X - 24, c.Y - 24, 48, 48);
        using (var b = new SolidBrush(lcd)) g.FillEllipse(b, c.X - 9, c.Y - 9, 18, 18);
        if (shown > .5f) using (var p = new Pen(Color.FromArgb(255, 88, 40), 6)) g.DrawArc(p, c.X - r - 8, c.Y - r - 8, r * 2 + 16, r * 2 + 16, -90, shown * 3.6f);
        using (var b = new SolidBrush(lit))
        using (var big = new Font("Bahnschrift", 38f, FontStyle.Bold))
        using (var tag = new Font("Bahnschrift", 9.5f, FontStyle.Bold))
        using (var small = new Font("Bahnschrift", 11.5f)) {
            g.DrawString("OSP 2", big, b, 234, 54);
            g.DrawString("S O U N D B O A R D", tag, b, 243, 118);
            g.DrawString(busy ? text + "  " + (int)shown + "%" : text, small, b, 242, 160);
        }
    }
}
