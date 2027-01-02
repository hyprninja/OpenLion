namespace OpenLion.Core.Tests;

sealed class TempDir : IDisposable
{
    public string Path { get; } = Directory.CreateTempSubdirectory("openlion-test").FullName;

    public string Sub(params string[] parts) => System.IO.Path.Combine([Path, .. parts]);

    public string File(string rel, string content, DateTime? mtime = null)
    {
        var p = Sub(rel.Split('/'));
        Directory.CreateDirectory(System.IO.Path.GetDirectoryName(p)!);
        System.IO.File.WriteAllText(p, content);
        if (mtime is { } t)
            System.IO.File.SetLastWriteTime(p, t);
        return p;
    }

    /// <summary>A built navigation/ folder's list of files, as the build step leaves it.</summary>
    public string ListMaps(string folder) => List(folder, Core.Cards.FileManifest.Navigation);

    /// <summary>The list beside a factory copy's card_root/ folder, as the copy step leaves it.</summary>
    public string ListCardRoot(string folder) => List(folder, "");

    /// <summary>A checked copy of a small factory card, as the copy step leaves it.</summary>
    public string FactoryCopy(string folder)
    {
        File(folder + "/navigation/cdrom.txt", "Volume: CD_TEST");
        File(folder + "/navigation/db_aunz/db/auz.mp0", "factory maps");
        File(folder + "/card_root/config/create_cd", "config");
        ListCardRoot(folder + "/card_root");
        Core.Cards.FileManifest.Write(Sub(folder, Core.Cards.CardCopier.ManifestName),
            Core.Cards.FileManifest.Of(Sub(folder, "navigation"), Core.Cards.FileManifest.Navigation));
        return Sub(folder);
    }

    string List(string folder, string prefix)
    {
        var full = Sub(folder.Split('/'));
        Core.Cards.FileManifest.Write(Core.Cards.FileManifest.PathFor(full), Core.Cards.FileManifest.Of(full, prefix));
        return full;
    }

    /// <summary>Changes one byte of a file and nothing else about it.</summary>
    public void Damage(string rel)
    {
        var path = Sub(rel.Split('/'));
        var time = System.IO.File.GetLastWriteTimeUtc(path);
        var bytes = System.IO.File.ReadAllBytes(path);
        bytes[bytes.Length / 2] ^= 0xFF;
        System.IO.File.WriteAllBytes(path, bytes);
        System.IO.File.SetLastWriteTimeUtc(path, time);
    }

    public void Dispose()
    {
        try { Directory.Delete(Path, true); } catch (Exception e) when (e is IOException or UnauthorizedAccessException) { }
    }
}
