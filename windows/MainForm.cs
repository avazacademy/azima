using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace Azima;

/// <summary>https://azima.uz saytini dastur oynasida ochadi.</summary>
class MainForm : Form
{
    const string Host = "azima.uz", Start = "https://" + Host + "/kirish";  // kirgan odamni sayt o'z bo'limiga o'tkazadi
    const string RuntimeUrl = "https://go.microsoft.com/fwlink/p/?LinkId=2124703";
    static readonly Color Back = ColorTranslator.FromHtml("#FDF3F2"), Wine = ColorTranslator.FromHtml("#7A1638");

    readonly WebView2 web = new() { Dock = DockStyle.Fill, DefaultBackgroundColor = Back };
    readonly TableLayoutPanel panel = new() { Dock = DockStyle.Fill, BackColor = Back, ColumnCount = 1, RowCount = 5 };
    readonly Label title = new() { AutoSize = true, Anchor = AnchorStyles.None, Font = new Font("Segoe UI", 20, FontStyle.Bold), ForeColor = ColorTranslator.FromHtml("#4F0C24") };
    readonly Label text = new() { AutoSize = true, TextAlign = ContentAlignment.MiddleCenter, Anchor = AnchorStyles.None, Font = new Font("Segoe UI", 11), ForeColor = ColorTranslator.FromHtml("#7D646B"), Margin = new Padding(3, 8, 3, 18) };
    readonly Button button = new() { AutoSize = true, Anchor = AnchorStyles.None, Font = new Font("Segoe UI", 11, FontStyle.Bold), BackColor = Wine, ForeColor = Color.White, FlatStyle = FlatStyle.Flat, TextAlign = ContentAlignment.MiddleCenter, Padding = new Padding(18, 8, 18, 8), Cursor = Cursors.Hand };
    Action onButton;
    string failedUrl;
    DateTime downloadAt, abortAt;

    public MainForm()
    {
        Text = "Azima";
        AutoScaleMode = AutoScaleMode.Dpi;
        BackColor = Back;
        MinimumSize = new Size(420, 560);
        var area = Screen.PrimaryScreen.WorkingArea;
        Size = new Size(Math.Min(1280, area.Width), Math.Min(860, area.Height));
        StartPosition = FormStartPosition.CenterScreen;
        try { Icon = Icon.ExtractAssociatedIcon(Assembly.GetExecutingAssembly().Location); } catch (ArgumentException) { }
        button.FlatAppearance.BorderSize = 0;
        button.Click += (_, _) => onButton?.Invoke();
        panel.RowStyles.Add(new RowStyle(SizeType.Percent, 45));
        for (var i = 0; i < 3; i++) panel.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        panel.RowStyles.Add(new RowStyle(SizeType.Percent, 55));
        panel.Controls.Add(title, 0, 1);
        panel.Controls.Add(text, 0, 2);
        panel.Controls.Add(button, 0, 3);
        Controls.Add(panel);
        Controls.Add(web);
        Message("Azima", "Ochilmoqda...", null, null);
        Load += async (_, _) =>
        {
            _ = Updater.Loop("https://" + Host);
            await Open();
        };
    }

    void Message(string head, string body, string action, Action run)
    {
        title.Text = head;
        text.Text = body;
        button.Visible = action != null;
        button.Text = action ?? "";
        onButton = run;
        panel.Visible = true;
        panel.BringToFront();
    }

    async Task Open()
    {
        Message("Azima", "Ochilmoqda...", null, null);
        try
        {
            CoreWebView2Environment.SetLoaderDllFolderPath(LoaderFolder());
            var env = await CoreWebView2Environment.CreateAsync(null, Path.Combine(Program.Home, "malumot"));
            await web.EnsureCoreWebView2Async(env);
        }
        catch (WebView2RuntimeNotFoundException)
        {
            Message("Bitta qadam qoldi", "Dastur ishlashi uchun Microsoft Edge WebView2 kerak. U bepul.\nYuklab olib o'rnating, keyin Azima'ni qayta oching.",
                "WebView2 ni yuklab olish", () => Outside(RuntimeUrl));
            return;
        }
        catch (Exception e)
        {
            Program.Log(e);
            Message("Dastur ochilmadi", "Kompyuterni qayta yoqib, yana urinib ko'ring.\nHozircha saytdan foydalanishingiz mumkin.", "Saytni ochish", () => Outside("https://" + Host));
            return;
        }
        var core = web.CoreWebView2;
        core.Settings.AreDevToolsEnabled = false;
        core.Settings.IsStatusBarEnabled = false;
        core.Settings.UserAgent += " AzimaApp/" + Assembly.GetExecutingAssembly().GetName().Version.ToString(2);
        core.NavigationStarting += (_, e) =>
        {
            if (Inside(e.Uri)) return;
            e.Cancel = true;
            Outside(e.Uri);
        };
        core.NewWindowRequested += (_, e) =>
        {
            e.Handled = true;
            if (Inside(e.Uri)) core.Navigate(e.Uri); else Outside(e.Uri);
        };
        core.DownloadStarting += (_, e) => Downloading(e);
        core.NavigationCompleted += (_, e) => Finished(e);
        core.DocumentTitleChanged += (_, _) => Text = string.IsNullOrWhiteSpace(core.DocumentTitle) ? "Azima" : core.DocumentTitle;
        core.ProcessFailed += (_, e) =>
        {
            if (e.ProcessFailedKind == CoreWebView2ProcessFailedKind.BrowserProcessExited)
                Message("Dastur to'xtab qoldi", "Azima'ni yopib, qaytadan oching.", "Yopish", Close);
            else if (e.ProcessFailedKind == CoreWebView2ProcessFailedKind.RenderProcessExited) core.Reload();
        };
        core.Navigate(Start);
    }

    /// <summary>Yuklash ham sahifa o'tishi bo'lib boshlanib, "uzilib" tugaydi. Bu internet xatosi emas.</summary>
    void Downloading(CoreWebView2DownloadStartingEventArgs e)
    {
        downloadAt = DateTime.UtcNow;
        if (Recent(abortAt)) panel.Visible = false;
        if (!Ours(e.DownloadOperation.Uri) || new Uri(e.DownloadOperation.Uri).AbsolutePath != "/ilova/windows") return;
        e.Cancel = e.Handled = true;  // dasturning o'zini fayl qilib yuklash shart emas: shu yerda yangilanadi
        _ = UpdateNow();
    }

    static bool Recent(DateTime t) => DateTime.UtcNow - t < TimeSpan.FromSeconds(5);

    async Task UpdateNow()
    {
        void Back() => panel.Visible = false;
        Message("Yangilanmoqda", "Yangi versiya yuklanyapti, bir daqiqacha kuting.", null, null);
        try
        {
            if (await Task.Run(() => Updater.Now("https://" + Host)))
                Message("Yangi versiya tayyor", "Azima qayta ochilsa, yangisi ishlaydi.", "Qayta ochish", Program.Restart);
            else Message("Sizda eng yangi versiya", "Hech narsa yuklash shart emas.", "Davom etish", Back);
        }
        catch (Exception e)
        {
            Program.Log(e);
            Message("Yangilab bo'lmadi", "Internetni tekshirib, keyinroq qayta urinib ko'ring.\nHozirgi versiya ishlayveradi.", "Davom etish", Back);
        }
    }

    void Finished(CoreWebView2NavigationCompletedEventArgs e)
    {
        if (e.IsSuccess || e.HttpStatusCode != 0)
        {
            panel.Visible = false;
            web.Focus();
        }
        else if (e.WebErrorStatus == CoreWebView2WebErrorStatus.ConnectionAborted && Recent(downloadAt)) { }
        else if (e.WebErrorStatus != CoreWebView2WebErrorStatus.OperationCanceled)  // bekor qilingani: havola tashqarida ochildi
        {
            abortAt = e.WebErrorStatus == CoreWebView2WebErrorStatus.ConnectionAborted ? DateTime.UtcNow : default;
            failedUrl = Ours(web.Source?.ToString()) ? web.Source.ToString() : Start;
            Message("Internet yo'q", "Sahifa ochilmadi. Internetni tekshirib, qayta urinib ko'ring.", "Qayta urinish", () =>
            {
                Message("Azima", "Ochilmoqda...", null, null);
                web.CoreWebView2.Navigate(failedUrl);
            });
        }
    }

    static bool Https(string url, out Uri u) => Uri.TryCreate(url, UriKind.Absolute, out u) && u.Scheme == "https";

    static bool Ours(string url) => Https(url, out var u) && (u.Host == Host || u.Host == "www." + Host);

    /// <summary>To'lov sahifasi va undan ochiladigan bank tasdig'i dastur ichida qoladi, aks holda to'lov uzilib qoladi.</summary>
    bool Inside(string url)
    {
        if (!Https(url, out var u)) return url == "about:blank";
        if (Ours(url) || u.Host == "my.click.uz" || u.Host == "checkout.paycom.uz") return true;
        return web.Source is { Scheme: "https" } now && !Ours(now.ToString());
    }

    /// <summary>Boshqa sayt, Telegram yoki telefon raqami kompyuterdagi o'z dasturida ochiladi.</summary>
    void Outside(string url)
    {
        if (!Uri.TryCreate(url, UriKind.Absolute, out var u) || Array.IndexOf(new[] { "https", "http", "tel", "mailto", "tg" }, u.Scheme) < 0) return;
        try { Process.Start(new ProcessStartInfo(u.AbsoluteUri) { UseShellExecute = true }); }
        catch (Win32Exception) { MessageBox.Show(this, "Buni ochadigan dastur topilmadi:\n" + url, "Azima"); }
    }

    static string LoaderFolder()
    {
        var arch = RuntimeInformation.ProcessArchitecture.ToString();
        var dir = Path.Combine(Program.Home, "lib", typeof(CoreWebView2).Assembly.GetName().Version + "-" + arch);
        var file = Path.Combine(dir, "WebView2Loader.dll");
        using var s = Program.Resource("loader." + arch);
        if (!File.Exists(file) || new FileInfo(file).Length != s.Length)
        {
            Directory.CreateDirectory(dir);
            File.WriteAllBytes(file, Program.Read(s));
        }
        return dir;
    }
}
