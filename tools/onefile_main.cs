// One EXE that holds the whole program (작업방 #292): the only way to share it at the company is the document system
// U-dock, which opens files from a folder it clears again (Documents\DCTM\view).
//
// This EXE carries the checked package ZIP behind its own code.  When it is started it copies the program to
//   %LOCALAPPDATA%\<product>\program\<first 12 digits of the ZIP's SHA-256>
// starts it from there and ends.  From then on nothing is read from where the EXE was, so it may disappear.
// The next start only looks whether every file is still there (size) and puts back what is missing.
//
// Built with the C# 5 compiler that is part of every Windows 10/11 (.NET Framework 4): no newer syntax here.
// End of the EXE: ... ZIP | offset (8) | length (8) | SHA-256 (32) | "ANALYSIS-ONEFILE"
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle(Product.Title)]
[assembly: AssemblyProduct(Product.Name)]

/// <summary>What the user can act on; its text is shown as it is.</summary>
class Problem : Exception
{
    public Problem(string text) : base(text) { }
}

/// <summary>The ZIP inside the EXE, as a stream of its own.</summary>
class Part : Stream
{
    readonly Stream file;
    readonly long start, length;
    long at;

    public Part(Stream file, long start, long length) { this.file = file; this.start = start; this.length = length; }
    public override bool CanRead { get { return true; } }
    public override bool CanSeek { get { return true; } }
    public override bool CanWrite { get { return false; } }
    public override long Length { get { return length; } }
    public override long Position { get { return at; } set { at = value; } }
    public override void Flush() { }
    public override void SetLength(long value) { throw new NotSupportedException(); }
    public override void Write(byte[] buffer, int offset, int count) { throw new NotSupportedException(); }

    public override long Seek(long offset, SeekOrigin origin)
    {
        at = offset + (origin == SeekOrigin.Begin ? 0 : origin == SeekOrigin.Current ? at : length);
        return at;
    }

    public override int Read(byte[] buffer, int offset, int count)
    {
        count = (int)Math.Min(count, Math.Max(0, length - at));
        if (count == 0) return 0;
        file.Position = start + at;
        int got = file.Read(buffer, offset, count);
        at += got;
        return got;
    }
}

static class Program
{
    const string Magic = "ANALYSIS-ONEFILE";
    const int Tail = 8 + 8 + 32 + 16;
    const string Ready = ".ready";              // written last: every file was copied

    static string Home
    {
        get
        {
            string local = Environment.GetEnvironmentVariable("LOCALAPPDATA");     // as suite/core.py user_dir()
            if (string.IsNullOrEmpty(local)) local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            return Path.Combine(local, Product.Name);
        }
    }

    [STAThread]
    static int Main(string[] args)
    {
        bool quiet = args.Length > 0;           // --prepare-only, --check…: no windows, the exit code says it
        try
        {
            string folder;
            using (Mutex one = new Mutex(false, @"Local\" + Product.Name + "-onefile"))      // two double-clicks
            {
                try { one.WaitOne(); } catch (AbandonedMutexException) { }
                try { folder = Prepare(quiet); }
                finally { one.ReleaseMutex(); }
            }
            if (args.Length == 1 && args[0] == "--prepare-only") return 0;
            int code = Start(folder, args);
            if (!quiet) RemoveOld(folder);
            return code;
        }
        catch (Exception error)
        {
            string text = error is Problem ? error.Message
                : "프로그램을 준비하지 못했습니다. 다시 실행해도 같으면 이 내용을 알려 주세요.\n\n" + error.Message;
            try
            {
                Directory.CreateDirectory(Home);
                File.WriteAllText(Path.Combine(Home, "실행_오류.txt"), text + "\r\n\r\n" + error, new UTF8Encoding(true));
            }
            catch (Exception) { }
            if (!quiet) MessageBox.Show(text, Product.Title, MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return 1;
        }
    }

    /// <summary>The program's folder with every file in it.</summary>
    static string Prepare(bool quiet)
    {
        using (FileStream exe = new FileStream(Assembly.GetExecutingAssembly().Location, FileMode.Open, FileAccess.Read,
                                               FileShare.Read | FileShare.Delete, 1 << 16))
        {
            const string broken = "이 실행 파일이 온전하지 않습니다. 파일을 처음부터 다시 내려받아 주세요.";
            if (exe.Length < Tail) throw new Problem(broken);
            exe.Position = exe.Length - Tail;
            byte[] tail = new BinaryReader(exe).ReadBytes(Tail);
            long start = BitConverter.ToInt64(tail, 0), length = BitConverter.ToInt64(tail, 8);
            if (Encoding.ASCII.GetString(tail, 48, 16) != Magic || start < 0 || length < 0 || start + length + Tail != exe.Length)
                throw new Problem(broken);
            string sha = BitConverter.ToString(tail, 16, 32).Replace("-", "").ToLowerInvariant();
            string folder = Path.Combine(Path.Combine(Home, "program"), sha.Substring(0, 12));
            string ready = Path.Combine(folder, Ready);
            Part zip = new Part(exe, start, length);
            using (ZipArchive archive = new ZipArchive(zip, ZipArchiveMode.Read, true))
            {
                bool all = !File.Exists(ready);
                List<ZipArchiveEntry> missing = new List<ZipArchiveEntry>();
                long bytes = 0;
                foreach (ZipArchiveEntry entry in archive.Entries)
                {
                    FileInfo file = new FileInfo(Target(folder, entry));
                    if (!all && file.Exists && file.Length == entry.Length) continue;
                    missing.Add(entry);
                    bytes += entry.Length;
                }
                if (missing.Count > 0)
                {
                    Directory.CreateDirectory(folder);
                    long free = new DriveInfo(Path.GetPathRoot(Path.GetFullPath(folder))).AvailableFreeSpace;
                    if (free < bytes + (50L << 20))
                        throw new Problem(string.Format("디스크 공간이 모자랍니다. {0:N0} MB가 필요한데 {1:N0} MB 남아 있습니다.\n{2}",
                                                        (bytes >> 20) + 50, free >> 20, folder));
                    Copy(folder, zip, sha, missing, bytes, quiet, broken);
                }
            }
            File.WriteAllText(ready, sha);      // also says when this version was last used
            return folder;
        }
    }

    static string Target(string folder, ZipArchiveEntry entry)
    {
        string name = entry.FullName.Replace('\\', '/');
        if (!name.StartsWith(Product.Name + "/", StringComparison.Ordinal) || ("/" + name + "/").Contains("/../"))
            throw new Problem("알 수 없는 파일이 들어 있습니다: " + name);
        return Path.Combine(folder, name.Substring(Product.Name.Length + 1).Replace('/', Path.DirectorySeparatorChar));
    }

    static void Copy(string folder, Part zip, string sha, List<ZipArchiveEntry> entries, long bytes, bool quiet, string broken)
    {
        int permille = 0;
        Exception failed = null;
        ThreadStart work = delegate
        {
            try
            {
                zip.Position = 0;               // a download that was cut or changed is found before anything is started
                using (SHA256 hash = SHA256.Create())
                    if (BitConverter.ToString(hash.ComputeHash(zip)).Replace("-", "").ToLowerInvariant() != sha)
                        throw new Problem(broken);
                byte[] buffer = new byte[1 << 17];
                long done = 0;
                foreach (ZipArchiveEntry entry in entries)
                {
                    string target = Target(folder, entry);
                    Directory.CreateDirectory(Path.GetDirectoryName(target));
                    using (Stream from = entry.Open())
                    using (FileStream to = new FileStream(target, FileMode.Create, FileAccess.Write, FileShare.None))
                    {
                        int got;
                        while ((got = from.Read(buffer, 0, buffer.Length)) > 0)
                        {
                            to.Write(buffer, 0, got);
                            done += got;
                            permille = (int)(done * 1000 / Math.Max(1, bytes));
                        }
                    }
                }
            }
            catch (Exception error) { failed = error; }
        };
        if (quiet) work();
        else
        {
            Thread thread = new Thread(work);
            thread.IsBackground = true;
            thread.Start();
            Wait(thread, delegate { return permille; });
        }
        if (failed is Problem) throw failed;
        if (failed != null)
            throw new Problem("프로그램 파일을 이 PC에 복사하지 못했습니다. 이미 켜져 있는 " + Product.Title
                              + "을(를) 모두 닫고 다시 실행해 주세요.\n" + folder + "\n\n(오류 내용: " + failed.Message + ")");
    }

    /// <summary>The first start takes a while: say so, with a bar.  Closing the window does not stop the copying.</summary>
    static void Wait(Thread thread, Func<int> permille)
    {
        Application.EnableVisualStyles();
        using (Form form = new Form())
        using (System.Windows.Forms.Timer timer = new System.Windows.Forms.Timer())
        {
            form.Text = Product.Title;
            form.Font = new Font("Malgun Gothic", 10);
            form.AutoScaleMode = AutoScaleMode.Font;
            form.ClientSize = new Size(440, 110);
            form.FormBorderStyle = FormBorderStyle.FixedDialog;
            form.ControlBox = false;
            form.StartPosition = FormStartPosition.CenterScreen;
            Label label = new Label();
            label.Text = "처음 실행 준비 중입니다. 다음부터는 바로 열립니다.";
            label.SetBounds(20, 20, 400, 30);
            ProgressBar bar = new ProgressBar();
            bar.Maximum = 1000;
            bar.SetBounds(20, 60, 400, 22);
            form.Controls.Add(label);
            form.Controls.Add(bar);
            timer.Interval = 100;
            timer.Tick += delegate
            {
                bar.Value = Math.Min(1000, permille());
                if (!thread.IsAlive) form.Close();
            };
            timer.Start();
            form.ShowDialog();
        }
        thread.Join();
    }

    static int Start(string folder, string[] args)
    {
        StringBuilder line = new StringBuilder();
        foreach (string arg in args)
            line.Append(line.Length > 0 ? " \"" : "\"").Append(arg.TrimEnd('\\')).Append('"');
        ProcessStartInfo info = new ProcessStartInfo(Path.Combine(folder, Product.Name + ".exe"), line.ToString());
        info.UseShellExecute = false;
        info.WorkingDirectory = folder;
        Process process;
        try { process = Process.Start(info); }
        catch (System.ComponentModel.Win32Exception error)
        {
            throw new Problem("이 PC의 보안 설정이 프로그램 실행을 막은 것 같습니다. 전산 담당자에게 아래 폴더의 실행을 허용해 달라고 해 주세요.\n"
                              + folder + "\n\n(오류 내용: " + error.Message + ")");
        }
        if (args.Length == 0) return 0;         // the EXE is let go at once: it may be cleared away now
        process.WaitForExit();
        return process.ExitCode;
    }

    /// <summary>Keeps this version and the one used before it; older ones go, unless they are running.</summary>
    static void RemoveOld(string folder)
    {
        try
        {
            List<DirectoryInfo> others = new List<DirectoryInfo>();
            foreach (DirectoryInfo other in new DirectoryInfo(Path.GetDirectoryName(folder)).GetDirectories())
                if (Regex.IsMatch(other.Name, @"^[0-9a-f]{12}(\.old)?$") && other.Name != Path.GetFileName(folder)) others.Add(other);
            others.Sort(delegate(DirectoryInfo a, DirectoryInfo b) { return Used(b).CompareTo(Used(a)); });
            for (int i = 0; i < others.Count; i++)
            {
                bool half = others[i].Name.EndsWith(".old", StringComparison.Ordinal);
                if (i == 0 && !half) continue;
                try
                {
                    string old = half ? others[i].FullName : others[i].FullName + ".old";
                    if (!half) Directory.Move(others[i].FullName, old);       // refused while a file in it is in use
                    Directory.Delete(old, true);
                }
                catch (Exception) { }
            }
        }
        catch (Exception) { }
    }

    static DateTime Used(DirectoryInfo folder)
    {
        return File.GetLastWriteTimeUtc(Path.Combine(folder.FullName, Ready));
    }
}
