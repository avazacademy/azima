using System;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;
using System.Windows.Forms;

namespace Azima;

/// <summary>Yuklab olingan faylni doimiy joyga ko'chirib, ish stoli va Boshlash menyusiga yorliq qo'yadi. Administrator huquqi kerak emas.</summary>
static class Installer
{
    static readonly string Target = Path.Combine(Program.Home, "Azima.exe"), Declined = Path.Combine(Program.Home, "yorliqsiz");

    public static void Offer()
    {
        var me = Assembly.GetExecutingAssembly().Location;
        if (string.Equals(Path.GetFullPath(me), Target, StringComparison.OrdinalIgnoreCase)) return;
        if (File.Exists(Target))
        {
            if (AssemblyName.GetAssemblyName(Target).Version < Assembly.GetExecutingAssembly().GetName().Version) File.Copy(me, Target, true);
            return;
        }
        if (File.Exists(Declined)) return;
        if (MessageBox.Show("Azima belgisi ish stoliga qo'yilsinmi?\n\nKeyingi safar dasturni o'sha yerdan ochasiz.", "Azima",
                MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes)
        {
            File.WriteAllText(Declined, "");
            return;
        }
        File.Copy(me, Target, true);
        Shortcut(Environment.SpecialFolder.DesktopDirectory);
        Shortcut(Environment.SpecialFolder.Programs);
    }

    static void Shortcut(Environment.SpecialFolder folder)
    {
        var link = (IShellLinkW)new ShellLink();
        link.SetPath(Target);
        link.SetWorkingDirectory(Program.Home);
        link.SetDescription("Azima, go'zallik salonlari");
        ((IPersistFile)link).Save(Path.Combine(Environment.GetFolderPath(folder), "Azima.lnk"), true);
    }

    [ComImport, Guid("00021401-0000-0000-C000-000000000046")]
    class ShellLink { }

    // Metodlar tartibi Windows'dagi bilan bir xil bo'lishi shart
    [ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("000214F9-0000-0000-C000-000000000046")]
    interface IShellLinkW
    {
        void GetPath(IntPtr file, int size, IntPtr data, uint flags);
        void GetIDList(out IntPtr id);
        void SetIDList(IntPtr id);
        void GetDescription(IntPtr name, int size);
        void SetDescription([MarshalAs(UnmanagedType.LPWStr)] string name);
        void GetWorkingDirectory(IntPtr dir, int size);
        void SetWorkingDirectory([MarshalAs(UnmanagedType.LPWStr)] string dir);
        void GetArguments(IntPtr args, int size);
        void SetArguments([MarshalAs(UnmanagedType.LPWStr)] string args);
        void GetHotkey(out short key);
        void SetHotkey(short key);
        void GetShowCmd(out int cmd);
        void SetShowCmd(int cmd);
        void GetIconLocation(IntPtr path, int size, out int index);
        void SetIconLocation([MarshalAs(UnmanagedType.LPWStr)] string path, int index);
        void SetRelativePath([MarshalAs(UnmanagedType.LPWStr)] string path, uint reserved);
        void Resolve(IntPtr window, uint flags);
        void SetPath([MarshalAs(UnmanagedType.LPWStr)] string file);
    }
}
