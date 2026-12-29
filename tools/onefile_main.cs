// One EXE that holds the whole program (작업방 #292): the only way to share it at the company is the document system
// U-dock, which opens files from a folder it clears again (Documents\DCTM\view).
//
// This EXE carries the checked package ZIP behind its own code.  When it is started it copies the program to
//   %LOCALAPPDATA%\<product>\program\<first 12 digits of the EXE's SHA-256>
// starts it from there and ends.  From then on nothing is read from where the EXE was, so it may disappear.
// Every start (작업방 #295) checks the whole EXE and every program file by SHA-256, and puts back what is missing or
// damaged.  An older version is removed only when it holds nothing but program files; work saved there stays.
//
// Built with the C# 5 compiler that is part of every Windows 10/11 (.NET Framework 4): no newer syntax here.
// End of the EXE: ... ZIP | list | ZIP's offset (8) | ZIP's length (8) | SHA-256 of all before it (32) | "ANALYSIS-ONEFILE"
// The list has one line per file of the ZIP: SHA-256, two spaces, path in the program's folder (UTF-8).
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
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
    const int Unhashed = 32 + 16;               // the end of the tail that the SHA-256 does not cover
    const string Ready = ".ready";              // written last: every file is there and has the right SHA-256
    const string Files = ".files";              // the list, kept with the program: says later which files are ours
    const string New = ".new";                  // a program file while it is being written
    const string Broken = "이 실행 파일이 온전하지 않습니다. 파일을 처음부터 다시 내려받아 주세요.";

    static volatile string doing = "";          // for the window, written by the working thread
    static volatile int permille;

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
            Normal();
            string folder = null;
            using (Mutex one = Lock())
            {
                Take(one, Timeout.Infinite);                    // two double-clicks
                try { InBackground(quiet, delegate { folder = Prepare(); }); }
                finally { one.ReleaseMutex(); }
            }
            if (args.Length == 1 && args[0] == "--prepare-only") return 0;
            int code = Start(folder, args);
            if (!quiet)
            {
                StepBack();
                RemoveOld(folder);
            }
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

    /// <summary>What starts this EXE may run at a low priority, and Windows hands that on to the program (이슈 #62).</summary>
    static void Normal()
    {
        try
        {
            using (Process me = Process.GetCurrentProcess())
                if (me.PriorityClass == ProcessPriorityClass.Idle || me.PriorityClass == ProcessPriorityClass.BelowNormal)
                    me.PriorityClass = ProcessPriorityClass.Normal;
        }
        catch (Exception) { }
    }

    [DllImport("kernel32.dll")] static extern IntPtr GetCurrentProcess();
    [DllImport("kernel32.dll")] static extern bool SetPriorityClass(IntPtr process, uint mode);

    /// <summary>The program is open now.  Looking through old versions reads about 1 GB each: only with the processor and
    /// disk time nobody else wants (PROCESS_MODE_BACKGROUND_BEGIN), or the first minute of work is slow (이슈 #62).</summary>
    static void StepBack()
    {
        try { SetPriorityClass(GetCurrentProcess(), 0x00100000); } catch (Exception) { }
    }

    static Mutex Lock() { return new Mutex(false, @"Local\" + Product.Name + "-onefile"); }

    static bool Take(Mutex one, int wait)
    {
        try { return one.WaitOne(wait); } catch (AbandonedMutexException) { return true; }
    }

    static string Hex(byte[] hash) { return BitConverter.ToString(hash).Replace("-", "").ToLowerInvariant(); }

    static string Sha(Stream data, Action<long> progress)
    {
        using (SHA256 hash = new SHA256Cng())       // the one of Windows: several times as fast as the managed one
        {
            byte[] buffer = new byte[1 << 18];
            long done = 0;
            int got;
            while ((got = data.Read(buffer, 0, buffer.Length)) > 0)
            {
                hash.TransformBlock(buffer, 0, got, null, 0);
                done += got;
                if (progress != null) progress(done);
            }
            hash.TransformFinalBlock(buffer, 0, 0);
            return Hex(hash.Hash);
        }
    }

    /// <summary>True when the file is there with these contents.</summary>
    static bool Same(string path, string sha)
    {
        try
        {
            using (FileStream file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete, 1))
                return Sha(file, null) == sha;
        }
        catch (IOException) { return false; }
        catch (UnauthorizedAccessException) { return false; }
    }

    static Dictionary<string, string> ReadList(string text)
    {
        Dictionary<string, string> list = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        foreach (string line in text.Split('\n'))
            if (line.Length > 66) list[line.Substring(66)] = line.Substring(0, 64);
        return list;
    }

    /// <summary>The program's folder with every file in it, each one checked.</summary>
    static string Prepare()
    {
        using (FileStream exe = new FileStream(Assembly.GetExecutingAssembly().Location, FileMode.Open, FileAccess.Read,
                                               FileShare.Read | FileShare.Delete, 1 << 16))
        {
            if (exe.Length < Tail) throw new Problem(Broken);
            exe.Position = exe.Length - Tail;
            byte[] tail = new BinaryReader(exe).ReadBytes(Tail);
            long start = BitConverter.ToInt64(tail, 0), length = BitConverter.ToInt64(tail, 8);
            long names = exe.Length - Tail - start - length;
            if (Encoding.ASCII.GetString(tail, 48, 16) != Magic || start < 0 || length < 0 || names < 0 || names > 1 << 26)
                throw new Problem(Broken);
            string sha = Hex(tail).Substring(32, 64);
            // a download that was cut or changed is found at every start, before anything is read from it or started
            doing = "프로그램 파일을 확인하고 있습니다.";
            if (Sha(new Part(exe, 0, exe.Length - Unhashed), delegate(long done) { permille = (int)(done * 300 / exe.Length); }) != sha)
                throw new Problem(Broken);
            exe.Position = start + length;
            string text = Encoding.UTF8.GetString(new BinaryReader(exe).ReadBytes((int)names));
            Dictionary<string, string> list = ReadList(text);
            string folder = Path.Combine(Path.Combine(Home, "program"), sha.Substring(0, 12));
            string ready = Path.Combine(folder, Ready);
            using (ZipArchive archive = new ZipArchive(new Part(exe, start, length), ZipArchiveMode.Read, true))
            {
                List<ZipArchiveEntry> wrong = Wrong(folder, new List<ZipArchiveEntry>(archive.Entries), list);
                if (wrong.Count > 0)
                {
                    long bytes = 0;
                    foreach (ZipArchiveEntry entry in wrong) bytes += entry.Length;
                    Directory.CreateDirectory(folder);
                    File.Delete(ready);
                    File.WriteAllText(Path.Combine(folder, Files), text, new UTF8Encoding(false));     // also when this is cut short
                    long free = Free(folder);
                    if (free < bytes + (50L << 20))
                        throw new Problem(string.Format("디스크 공간이 모자랍니다. {0:N0} MB가 필요한데 {1:N0} MB 남아 있습니다.\n{2}",
                                                        (bytes >> 20) + 50, free >> 20, folder));
                    doing = wrong.Count == archive.Entries.Count ? "처음 실행 준비 중입니다. 다음부터는 더 빨리 열립니다."
                                                                 : "없어지거나 손상된 프로그램 파일을 다시 채우고 있습니다.";
                    try { Copy(folder, wrong, bytes); }
                    catch (Exception error)
                    {
                        if (error is Problem) throw;
                        throw new Problem("프로그램 파일을 이 PC에 복사하지 못했습니다. 이미 켜져 있는 " + Product.Title
                                          + "을(를) 모두 닫고 다시 실행해 주세요.\n" + folder + "\n\n(오류 내용: " + error.Message + ")");
                    }
                    doing = "복사한 프로그램 파일을 확인하고 있습니다.";
                    wrong = Wrong(folder, wrong, list);
                    if (wrong.Count > 0)
                        throw new Problem("이 PC에 복사한 프로그램 파일이 원본과 다릅니다. 보안 프로그램이 막았거나 디스크에 문제가 있을 수 있습니다. "
                                          + "다시 실행해도 같으면 전산 담당자에게 알려 주세요.\n" + Target(folder, wrong[0]));
                }
            }
            File.WriteAllText(Path.Combine(folder, Files), text, new UTF8Encoding(false));
            File.WriteAllText(ready, sha);      // also says when this version was last used
            return folder;
        }
    }

    /// <summary>The files that are missing or do not have the contents the EXE was built with.</summary>
    static List<ZipArchiveEntry> Wrong(string folder, List<ZipArchiveEntry> entries, Dictionary<string, string> list)
    {
        string[] paths = new string[entries.Count], shas = new string[entries.Count];
        long[] sizes = new long[entries.Count];
        long all = 1, done = 0;
        for (int i = 0; i < paths.Length; i++)
        {
            paths[i] = Target(folder, entries[i]);
            sizes[i] = entries[i].Length;
            all += sizes[i];
            if (!list.TryGetValue(Inside(entries[i]), out shas[i])) throw new Problem(Broken);
        }
        bool[] good = new bool[paths.Length];
        ParallelOptions some = new ParallelOptions();
        some.MaxDegreeOfParallelism = Math.Max(1, Math.Min(4, Environment.ProcessorCount));
        Parallel.For(0, paths.Length, some, delegate(int i)
        {
            FileInfo file = new FileInfo(paths[i]);
            good[i] = file.Exists && file.Length == sizes[i] && Same(paths[i], shas[i]);
            permille = 300 + (int)(Interlocked.Add(ref done, sizes[i]) * 700 / all);
        });
        List<ZipArchiveEntry> wrong = new List<ZipArchiveEntry>();
        for (int i = 0; i < good.Length; i++) if (!good[i]) wrong.Add(entries[i]);
        return wrong;
    }

    static long Free(string folder)
    {
        try { return new DriveInfo(Path.GetPathRoot(Path.GetFullPath(folder))).AvailableFreeSpace; }
        catch (Exception) { return long.MaxValue; }        // a user folder on the network has no drive: copying will tell
    }

    /// <summary>The file's path in the program's folder, as in the list.</summary>
    static string Inside(ZipArchiveEntry entry)
    {
        string name = entry.FullName.Replace('\\', '/');
        if (!name.StartsWith(Product.Name + "/", StringComparison.Ordinal) || ("/" + name + "/").Contains("/../"))
            throw new Problem("알 수 없는 파일이 들어 있습니다: " + name);
        return name.Substring(Product.Name.Length + 1);
    }

    static string Target(string folder, ZipArchiveEntry entry)
    {
        return Path.Combine(folder, Inside(entry).Replace('/', Path.DirectorySeparatorChar));
    }

    static void Copy(string folder, List<ZipArchiveEntry> entries, long bytes)
    {
        byte[] buffer = new byte[1 << 17];
        long done = 0;
        foreach (ZipArchiveEntry entry in entries)
        {
            string target = Target(folder, entry);
            Directory.CreateDirectory(Path.GetDirectoryName(target));
            using (Stream from = entry.Open())
            using (FileStream to = new FileStream(target + New, FileMode.Create, FileAccess.Write, FileShare.None))
            {
                int got;
                while ((got = from.Read(buffer, 0, buffer.Length)) > 0)
                {
                    to.Write(buffer, 0, got);
                    done += got;
                    permille = (int)(done * 1000 / Math.Max(1, bytes));
                }
            }
            File.Delete(target);                // refused while a running program uses it: nothing half-written is left
            File.Move(target + New, target);
        }
    }

    static void InBackground(bool quiet, ThreadStart work)
    {
        if (quiet) { work(); return; }
        Exception failed = null;
        Thread thread = new Thread(delegate() { try { work(); } catch (Exception error) { failed = error; } });
        thread.IsBackground = true;
        thread.Start();
        if (!thread.Join(700)) Wait(thread);    // no window that only flashes up
        if (failed is Problem) throw failed;
        if (failed != null) throw new Exception(failed.Message, failed);
    }

    /// <summary>Checking and the first copying take a while: say so, with a bar.  Closing the window does not stop the copying.</summary>
    static void Wait(Thread thread)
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
            label.Text = doing;
            label.SetBounds(20, 20, 400, 30);
            ProgressBar bar = new ProgressBar();
            bar.Maximum = 1000;
            bar.SetBounds(20, 60, 400, 22);
            form.Controls.Add(label);
            form.Controls.Add(bar);
            timer.Interval = 100;
            timer.Tick += delegate
            {
                label.Text = doing;
                bar.Value = Math.Max(0, Math.Min(1000, permille));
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

    /// <summary>Keeps this version and the one used before it.  Of the older ones only those go that are not running and hold
    /// nothing but program files: anything else in there may be someone's work (작업방 #295), then the folder is not touched.</summary>
    static void RemoveOld(string folder)
    {
        try
        {
            // not the lock of the start: a second double-click must not wait until the old versions are looked through (이슈 #62)
            using (Mutex one = new Mutex(false, @"Local\" + Product.Name + "-onefile-old"))
            {
                if (!Take(one, 0)) return;      // another start is already doing this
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
                        try { Remove(others[i].FullName, half); }
                        catch (Exception) { }
                    }
                }
                finally { one.ReleaseMutex(); }
            }
        }
        catch (Exception) { }
    }

    static void Remove(string folder, bool half)
    {
        List<string> files = new List<string>(), folders = new List<string>();
        DateTime used = Used(new DirectoryInfo(folder));
        if (!OnlyProgram(folder, files, folders)) return;
        string old = half ? folder : folder + ".old";
        if (!half)
            using (Mutex one = Lock())
            {
                if (!Take(one, 0)) return;              // a start is preparing its program, maybe this one: next time
                try
                {
                    if (Used(new DirectoryInfo(folder)) != used) return;       // started again while it was looked through
                    Directory.Move(folder, old);        // refused while a file in it is in use
                }
                finally { one.ReleaseMutex(); }
            }
        // one by one, only what was looked at: a file that came since then keeps its folder
        foreach (string file in files) File.Delete(old + file);
        foreach (string name in new string[] { "/checks/release_files.json", "/" + Files, "/" + Ready }) File.Delete(old + name);
        folders.Sort(delegate(string a, string b) { return b.Length.CompareTo(a.Length); });
        foreach (string sub in folders) Directory.Delete(old + sub);
        Directory.Delete(old);
    }

    /// <summary>True when every file is a program file with its original contents and every folder belongs to one.
    /// Gives the paths below the folder ("/modules/x.py"), without the lists themselves: those go last.</summary>
    static bool OnlyProgram(string folder, List<string> files, List<string> folders)
    {
        Dictionary<string, string> list = OwnFiles(folder);
        HashSet<string> parents = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        parents.Add("");
        parents.Add("checks");                  // of the lists, when the rest of a version is already gone
        foreach (string name in list.Keys)
            for (int cut = name.LastIndexOf('/'); cut > 0; cut = name.LastIndexOf('/', cut - 1)) parents.Add(name.Substring(0, cut));
        List<string> look = new List<string>();
        Stack<string> open = new Stack<string>();
        open.Push("");
        while (open.Count > 0)                  // the names first: quick, and most work is found by them
        {
            string at = open.Pop();
            foreach (FileSystemInfo item in new DirectoryInfo(folder + at).GetFileSystemInfos())
            {
                string path = at + "/" + item.Name, name = path.Substring(1);
                if ((item.Attributes & FileAttributes.ReparsePoint) != 0) return false;        // a link to somewhere else
                if (item is DirectoryInfo)
                {
                    if (!parents.Contains(name) && !(item.Name == "__pycache__" && parents.Contains(at.TrimStart('/')))) return false;
                    folders.Add(path);
                    open.Push(path);
                    continue;
                }
                if (name == Ready || name == Files || name == "checks/release_files.json") continue;
                files.Add(path);
                if (at.EndsWith("/__pycache__", StringComparison.Ordinal) && name.EndsWith(".pyc", StringComparison.Ordinal))
                    continue;                   // written by Python itself
                if (name.EndsWith(New, StringComparison.Ordinal) && list.ContainsKey(name.Substring(0, name.Length - New.Length)))
                    continue;                   // a copy that was interrupted
                if (!list.ContainsKey(name)) return false;
                look.Add(name);
            }
        }
        foreach (string name in look) if (!Same(folder + "/" + name, list[name])) return false;
        return true;
    }

    /// <summary>{path: SHA-256} of the files that version was made of.  Before #295 only the package's own list was there.</summary>
    static Dictionary<string, string> OwnFiles(string folder)
    {
        string file = Path.Combine(folder, Files);
        if (File.Exists(file)) return ReadList(File.ReadAllText(file, Encoding.UTF8));
        Dictionary<string, string> list = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        file = Path.Combine(Path.Combine(folder, "checks"), "release_files.json");
        if (File.Exists(file))
            foreach (Match one in Regex.Matches(File.ReadAllText(file, Encoding.UTF8), "\"([^\"\\\\]+)\"\\s*:\\s*\"([0-9a-f]{64})\""))
                list[one.Groups[1].Value] = one.Groups[2].Value;
        return list;
    }

    static DateTime Used(DirectoryInfo folder)
    {
        return File.GetLastWriteTimeUtc(Path.Combine(folder.FullName, Ready));
    }
}
