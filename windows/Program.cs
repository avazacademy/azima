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
        using var one = new Mutex(true, "Local\\Azima.uz", out var first);
        if (!first)
        {
            ShowRunning();
            return;
        }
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

    /// <summary>Dastur ochiq bo'lsa, ikkinchisi ochilmaydi, borining oynasi oldinga chiqadi.</summary>
    static void ShowRunning()
    {
        var me = Process.GetCurrentProcess();
        var p = Process.GetProcessesByName(me.ProcessName).FirstOrDefault(x => x.Id != me.Id && x.MainWindowHandle != IntPtr.Zero);
        if (p == null) return;
        if (IsIconic(p.MainWindowHandle)) ShowWindow(p.MainWindowHandle, 9);
        SetForegroundWindow(p.MainWindowHandle);
    }

    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h, int cmd);
}
