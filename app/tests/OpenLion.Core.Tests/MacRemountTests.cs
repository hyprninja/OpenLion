#if !WINDOWS
using System.Diagnostics;
using OpenLion.Core.Cards;
using OpenLion.Core.Drives;

namespace OpenLion.Core.Tests;

/// <summary>Unmounting and mounting a card again, with the real diskutil on a small FAT32 disk image.</summary>
[System.Runtime.Versioning.SupportedOSPlatform("macos")]
public sealed class MacRemountTests : IDisposable
{
    readonly TempDir _t = new();
    readonly string _device;

    public MacRemountTests()
    {
        var image = _t.Sub("card.dmg");
        Hdiutil("create", "-quiet", "-size", "40m", "-fs", "MS-DOS FAT32", "-layout", "MBRSPUD", "-volname", "OLTEST", image);
        // "/dev/disk4s1 <tab> DOS_FAT_32 <tab> /Volumes/OLTEST"
        _device = Hdiutil("attach", "-nobrowse", image).Split('\n').First(l => l.Contains("/Volumes/")).Split([' ', '\t'])[0];
    }

    public void Dispose()
    {
        Hdiutil("detach", "-force", _device);
        _t.Dispose();
    }

    static string Hdiutil(params string[] args)
    {
        var (code, output, error) = DiskUtil.Run("/usr/bin/hdiutil", TimeSpan.FromMinutes(1), args);
        Assert.True(code == 0, error);
        return output;
    }

    DriveSnapshot Card() => Assert.Single(DriveService.GetDrives(), d => d.DeviceNode == _device);

    [Fact]
    public void ACardLeftUnmountedByAFailedTryIsMountedAgain()
    {
        var card = Card();
        DiskUtil.Unmount(_device);
        Assert.False(DiskUtil.IsMounted(_device));
        Assert.Equal(card.VolumeSerial, MacCards.Remount(card).VolumeSerial);
        Assert.True(DiskUtil.IsMounted(_device));
    }

    [Fact]
    public void AFactoryCardIsMountedReadOnlyAndBackAgain()
    {
        var card = Card();
        Assert.True(MacCards.Remount(card, readOnly: true).IsReadOnly);
        Assert.False(MacCards.Remount(card).IsReadOnly);
    }

    [Fact]
    public void AWrittenCardIsReadBackFromTheCardItself()
    {
        var card = Card();
        _t.File("navigation/db_aunz/db/auz.mp0", new string('m', 3_000_000));
        var r = CardWriter.Write(_t.ListMaps("navigation"), card, () => new GuardResult(card, []), label: null);
        Assert.True(r.ReadFromCard);
        Assert.Equal(3_000_000, new FileInfo(Path.Combine(r.NavigationPath, "db_aunz", "db", "auz.mp0")).Length);
    }

    [Fact]
    public void ACardInUseIsWrittenButNotCalledFullyChecked()
    {
        var card = Card();
        _t.File("navigation/cdrom.txt", "maps");
        var busy = Path.Combine(card.Root, "in-use.txt");
        File.WriteAllText(busy, "x");
        using var open = File.OpenRead(busy);       // macOS won't unmount a volume with an open file
        var r = CardWriter.Write(_t.ListMaps("navigation"), card, () => new GuardResult(card, []), label: null);
        Assert.False(r.ReadFromCard);
        Assert.Equal("maps", File.ReadAllText(Path.Combine(r.NavigationPath, "cdrom.txt")));
    }

    [Fact]
    public void AHungToolIsStoppedAtItsTimeLimit()
    {
        var clock = Stopwatch.StartNew();
        var e = Assert.Throws<DiskUtilException>(() => DiskUtil.Run("/bin/sleep", TimeSpan.FromMilliseconds(300), "20"));
        Assert.Contains("didn't finish", e.Message);
        Assert.True(clock.Elapsed < TimeSpan.FromSeconds(10), $"took {clock.Elapsed}");
    }

    [Fact]
    public void ACardMacOsWontLetUsReadIsListedWithTheReason()
    {
        var info = new Dictionary<string, object>
        {
            ["DeviceNode"] = "/dev/disk9s1",
            ["ParentWholeDisk"] = "disk9",
            ["BusProtocol"] = "Secure Digital",
            ["FilesystemName"] = "MS-DOS FAT32",
            ["VolumeUUID"] = "11111111-2222-3333-4444-555555555555",
        };
        var locked = Directory.CreateDirectory(_t.Sub("locked")).FullName;
        File.SetUnixFileMode(locked, UnixFileMode.None);
        try
        {
            var d = DriveService.Read(info, locked, new HashSet<int>());
            Assert.True(d.AccessDenied);
            Assert.True(d.IsRemovable);
        }
        finally
        {
            File.SetUnixFileMode(locked, UnixFileMode.UserRead | UnixFileMode.UserWrite | UnixFileMode.UserExecute);
        }
    }
}
#endif
