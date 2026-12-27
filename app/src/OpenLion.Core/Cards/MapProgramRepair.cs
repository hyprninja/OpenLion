namespace OpenLion.Core.Cards;

/// <summary>The optional, experimental repair of the MY13 card's map program (openlion/dll_repair.py, report 29).</summary>
public static class MapProgramRepair
{
    /// <summary>The two faulty files. The engine changes no others and checks them again itself.</summary>
    static readonly (string Path, string Sha256)[] Faulty =
    [
        ("navigation/db_aunz/dbal/v008_006/dbal_dll.dll", "e56632d3a525679ef62ae09b9d663ddfac7bdce6e88028b0294f702e210b0869"),
        ("navigation/db_aunz/dbal/v009_003/dbal_dll.dll", "ac90ad34a7905bdabb81919ef07323cb30c0a5ade6f72ef9f85eb2fc0f6da4ad"),
    ];

    /// <summary>True if this factory card has both faulty files, whatever the card calls itself.</summary>
    public static bool Fits(IReadOnlyCollection<ManifestEntry> factoryCard) =>
        Faulty.All(f => factoryCard.Any(e => e.Path.Equals(f.Path, StringComparison.OrdinalIgnoreCase) && e.Sha256 == f.Sha256));
}
