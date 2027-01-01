using System.Diagnostics;
using System.IO;
using System.Runtime.ExceptionServices;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using OpenLion.Core;
using OpenLion.Core.Drives;
using OpenLion.ViewModels;

namespace OpenLion.Windows.Tests;

/// <summary>Opens the real window and draws every page. The compiler doesn't check a page's resources, styles or
/// bindings: a mistake there only shows when the page is drawn. With OPENLION_SCREENSHOTS set to a folder,
/// each page is saved there as a picture (CI keeps them with the run).</summary>
public sealed class MainWindowTests
{
    const int ScreenDpi = 96;

    [Fact]
    public void EveryPageDrawsWithoutBindingErrors() => OnUiThread(() =>
    {
        var home = Directory.CreateTempSubdirectory("openlion-window");
        AppPaths.Root = home.FullName;      // default settings, and nothing written to the user's own folder
        var bindingErrors = new BindingErrors();
        PresentationTraceSources.Refresh();
        PresentationTraceSources.DataBindingSource.Switch.Level = SourceLevels.Error;
        PresentationTraceSources.DataBindingSource.Listeners.Add(bindingErrors);
        var window = new MainWindow { ShowActivated = false, ShowInTaskbar = false };
        try
        {
            window.Show();
            var wizard = (MainViewModel)window.DataContext;
            InsertCard(wizard.Steps.OfType<FactoryMapsStep>().Single());
            var steps = wizard.Steps;
            AddTargets(steps.OfType<WriteCardStep>().Single());
            var page = ((DockPanel)window.Content).Children.OfType<ContentControl>().Single();
            foreach (var (place, step) in steps.Index())
            {
                page.Content = step;        // without OnEnter: no downloads, no drive checks
                Settle();
                Assert.True(VisualTreeHelper.GetChildrenCount(page) > 0, $"{step.Title} drew nothing");
                Save((FrameworkElement)window.Content, $"{place + 1:00} {step.Title}");
            }
            Assert.Empty(bindingErrors.Messages);
        }
        finally
        {
            window.Close();
            PresentationTraceSources.DataBindingSource.Listeners.Remove(bindingErrors);
            home.Delete(recursive: true);
        }
    });

    static readonly DriveSnapshot Card = new()
    {
        Root = @"E:\",
        Label = "NO NAME",
        FileSystem = "FAT32",
        IsRemovable = true,
        TotalBytes = 3_900_000_000,
    };

    /// <summary>A factory card, chosen, so that the list has the steps for it. And a disc beside it.</summary>
    static void InsertCard(FactoryMapsStep step)
    {
        step.Candidates.Add(new CardCandidate(Card, null));
        step.Candidates.Add(new DiscCandidate(@"D:\", IsImage: false, Number: 21373, Year: 2012));
        step.Selected = step.Candidates[0];
    }

    /// <summary>One of each kind of drive, so the list's own template is drawn too.</summary>
    static void AddTargets(WriteCardStep step)
    {
        step.Targets.Add(new TargetCandidate(new GuardResult(Card, []), WrittenByOpenLion: false));
        step.Targets.Add(new TargetCandidate(new GuardResult(Card, [new GuardFinding(GuardProblem.WriteProtected, "It's write-protected.")]), WrittenByOpenLion: false));
    }

    static void Settle() => Dispatcher.CurrentDispatcher.Invoke(() => { }, DispatcherPriority.ContextIdle);

    static void Save(FrameworkElement content, string name)
    {
        if (Environment.GetEnvironmentVariable("OPENLION_SCREENSHOTS") is not { Length: > 0 } folder)
            return;
        var picture = new RenderTargetBitmap((int)content.ActualWidth, (int)content.ActualHeight, ScreenDpi, ScreenDpi, PixelFormats.Pbgra32);
        picture.Render(content);
        var png = new PngBitmapEncoder();
        png.Frames.Add(BitmapFrame.Create(picture));
        Directory.CreateDirectory(folder);
        using var file = File.Create(Path.Combine(folder, name + ".png"));
        png.Save(file);
    }

    /// <summary>Windows only draws on a single-threaded-apartment thread, which the test runner's aren't.</summary>
    static void OnUiThread(Action test)
    {
        ExceptionDispatchInfo? failure = null;
        var thread = new Thread(() =>
        {
            try { test(); }
            catch (Exception e) { failure = ExceptionDispatchInfo.Capture(e); }
            finally { Dispatcher.CurrentDispatcher.InvokeShutdown(); }
        });
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        thread.Join();
        failure?.Throw();
    }

    sealed class BindingErrors : TraceListener
    {
        public List<string> Messages { get; } = [];
        public override void Write(string? message) { }
        public override void WriteLine(string? message) => Messages.Add(message ?? "");
    }
}
