namespace OpenLion.Core.Tests;

[Collection("state.json")]
public class InstanceLockTests
{
    [Fact]
    public void OnlyOneOpenLionWorksInAFolder()
    {
        using var t = new TempDir();
        var mine = AppPaths.Root;
        try
        {
            AppPaths.Root = t.Sub("home");
            using (var first = InstanceLock.TryTake())
            {
                Assert.NotNull(first);
                Assert.Null(InstanceLock.TryTake());
                AppPaths.Root = t.Sub("someone else's home");
                using var theirs = InstanceLock.TryTake();
                Assert.NotNull(theirs);
                AppPaths.Root = t.Sub("home");
            }
            using var next = InstanceLock.TryTake();        // the file is still there, as after a crash
            Assert.NotNull(next);
        }
        finally
        {
            AppPaths.Root = mine;
        }
    }
}
