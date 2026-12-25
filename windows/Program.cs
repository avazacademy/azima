using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;

namespace Azima;

static class Program
{
    public static readonly string Home = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Azima");

    static readonly Dictionary<string, Assembly> Loaded = new();

    static Mutex one;

    [STAThread]
    static void Main()
    {
        // WebView2 kutubxonalari exe ichida
        AppDomain.CurrentDomain.AssemblyResolve += (_, a) =>
        {
            var name = new AssemblyName(a.Name).Name + ".dll";
            lock (Loaded)
            {
                if (Loaded.TryGetValue(name, out var done)) return done;
                using var s = Resource(name);
                return s == null ? null : Loaded[name] = Assembly.Load(Read(s));
            }
        };
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        one = new Mutex(true, "Local\\Azima.uz", out var first);
        if (!first && !Replace()) return;
        Directory.CreateDirectory(Home);
        try { Installer.Offer(); } catch (Exception e) { Log(e); }  // o'rnatilmasa ham dastur ochilaveradi
        Run();
    }

    [MethodImpl(MethodImplOptions.NoInlining)]  // WebView2 turlari AssemblyResolve qo'yilgandan keyin yuklansin
    static void Run() => Application.Run(new MainForm());

    public static Stream Resource(string name) => Assembly.GetExecutingAssembly().GetManifestResourceStream(name);

    public static byte[] Read(Stream s)
    {
        using var m = new MemoryStream();
        s.CopyTo(m);
        return m.ToArray();
    }

    public static void Log(Exception e)
    {
        try { File.WriteAllText(Path.Combine(Home, "xato.txt"), DateTime.Now + "\r\n" + e); } catch (IOException) { } catch (UnauthorizedAccessException) { }
    }

    /// <summary>Dastur ochiq turibdi. Ochig'i eski versiya bo'lsa, u yopilib o'rniga shu ochiladi (true);
    /// aks holda ikkinchisi ochilmaydi, borining oynasi oldinga chiqadi.</summary>
    static bool Replace()
    {
        var self = Process.GetCurrentProcess().Id;
        // yuklangan fayl nomi "Azima (1).exe" bo'lishi mumkin
        var p = Process.GetProcesses().FirstOrDefault(x => x.Id != self && x.ProcessName.StartsWith("Azima", StringComparison.OrdinalIgnoreCase)
                                                           && x.MainWindowHandle != IntPtr.Zero && VersionOf(x) != null);
        if (p == null) return Wait(3);  // hozirgina yopilayotgan bo'lsa
        if (VersionOf(p) < Assembly.GetExecutingAssembly().GetName().Version)
        {
            p.CloseMainWindow();
            if (Wait(10)) return true;
            MessageBox.Show("Ochiq turgan Azima'ni yoping, keyin bu faylni qaytadan oching.", "Azima", MessageBoxButtons.OK, MessageBoxIcon.Information);
            return false;
        }
        if (IsIconic(p.MainWindowHandle)) ShowWindow(p.MainWindowHandle, 9);
        SetForegroundWindow(p.MainWindowHandle);
        return false;
    }

    static bool Wait(int seconds)
    {
        try { return one.WaitOne(TimeSpan.FromSeconds(seconds)); }
        catch (AbandonedMutexException) { return true; }
    }

    static Version VersionOf(Process p)
    {
        try
        {
            var v = p.MainModule.FileVersionInfo;
            return v.ProductName == "Azima" ? new Version(v.FileMajorPart, v.FileMinorPart, v.FileBuildPart, v.FilePrivatePart) : null;
        }
        catch (Exception e) when (e is System.ComponentModel.Win32Exception or InvalidOperationException or FileNotFoundException) { return null; }
    }

    /// <summary>Almashtirilgan faylni ochib, o'zi yopiladi.</summary>
    public static void Restart()
    {
        one.ReleaseMutex();
        one.Dispose();
        Process.Start(Assembly.GetExecutingAssembly().Location);
        Application.Exit();
    }

    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h, int cmd);
}
