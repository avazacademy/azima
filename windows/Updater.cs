using System;
using System.IO;
using System.Linq;
using System.Net;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;

namespace Azima;

/// <summary>Yangi versiyani fonda yuklab, ishlayotgan fayl o'rniga qo'yadi. Keyingi ochilishda yangisi ishlaydi.</summary>
static class Updater
{
    static readonly TimeSpan Every = TimeSpan.FromHours(6);
    static readonly byte[] Magic = Encoding.ASCII.GetBytes("AZIMASIG");

    static readonly string me = Assembly.GetExecutingAssembly().Location;
    static readonly object one = new();
    static Version have = Assembly.GetExecutingAssembly().GetName().Version;

    /// <summary>Hozir tekshiradi. true: diskda yangi versiya turibdi, dasturni qayta ochish kifoya.</summary>
    public static bool Now(string site)
    {
        lock (one)
        {
            have = Check(site, me, have);
            return Full(have) > Full(Assembly.GetExecutingAssembly().GetName().Version);
        }
    }

    public static async Task Loop(string site)
    {
        try { File.Delete(me + ".eski"); } catch (IOException) { } catch (UnauthorizedAccessException) { }
        while (true)
        {
            try { await Task.Run(() => Now(site)); }
            catch (WebException) { }  // internet yo'q: keyinroq
            catch (Exception e) { Program.Log(e); }  // yangilanmasa ham dastur ishlayveradi
            await Task.Delay(Every);
        }
    }

    /// <summary>Diskda turgan versiyani qaytaradi.</summary>
    public static Version Check(string site, string me, Version have)
    {
        using var net = new WebClient { Encoding = Encoding.UTF8 };
        var found = Regex.Match(net.DownloadString(site + "/ilova/windows/versiya"), "\"version\"\\s*:\\s*\"([\\d.]+)\"");
        if (!found.Success || !Version.TryParse(found.Groups[1].Value, out var offered) || Full(offered) <= Full(have)) return have;
        var data = net.DownloadData(site + "/ilova/windows");
        if (!Signed(data)) throw new InvalidDataException("Yangi fayl imzosi noto'g'ri");
        string fresh = me + ".yangi", old = me + ".eski";
        File.WriteAllBytes(fresh, data);
        try
        {
            var name = AssemblyName.GetAssemblyName(fresh);  // sayt aytganiga emas, faylning o'ziga ishonamiz
            if (name.Name != "Azima" || Full(name.Version) <= Full(have)) return have;
            if (File.Exists(old)) File.Delete(old);
            File.Move(me, old);  // ishlab turgan exe'ni o'chirib bo'lmaydi, lekin nomini o'zgartirsa bo'ladi
            try { File.Move(fresh, me); }
            catch { File.Move(old, me); throw; }
            return name.Version;
        }
        finally { if (File.Exists(fresh)) File.Delete(fresh); }
    }

    static Version Full(Version v) => new(v.Major, v.Minor, Math.Max(0, v.Build), Math.Max(0, v.Revision));

    /// <summary>Fayl oxirida: 384 bayt RSA imzo va "AZIMASIG" (windows/yig.sh qo'yadi).</summary>
    public static bool Signed(byte[] file)
    {
        var body = file.Length - Magic.Length - 384;
        if (body <= 0 || !file.Skip(file.Length - Magic.Length).SequenceEqual(Magic)) return false;
        using var s = Program.Resource("kalit") ?? throw new InvalidDataException("kalit yo'q");
        var hex = Encoding.ASCII.GetString(Program.Read(s)).Trim();
        var key = new byte[hex.Length / 2];
        for (var i = 0; i < key.Length; i++) key[i] = Convert.ToByte(hex.Substring(2 * i, 2), 16);
        using var rsa = RSA.Create();
        rsa.ImportParameters(new RSAParameters { Modulus = key, Exponent = new byte[] { 1, 0, 1 } });
        using var sha = SHA256.Create();
        return rsa.VerifyHash(sha.ComputeHash(file, 0, body), file.Skip(body).Take(384).ToArray(), HashAlgorithmName.SHA256, RSASignaturePadding.Pkcs1);
    }
}
