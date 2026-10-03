// MarketMind desktop launcher. Built by scripts\Install-DesktopLauncher.ps1 with the .NET Framework
// C# compiler that ships with Windows; the checkout path is embedded at build time.
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

internal static class MarketMindLauncher
{
    private const string RootPath = @"__ROOT_PATH__";

    [System.STAThread]
    private static int Main()
    {
        string script = Path.Combine(RootPath, "scripts", "Start-MarketMind.ps1");
        if (!File.Exists(script))
        {
            MessageBox.Show("MarketMind not found at:\n" + RootPath +
                "\n\nIf you moved the folder, double-click Launch-MarketMind.cmd in it once to rebuild this icon.",
                "MarketMind", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
        Process.Start(new ProcessStartInfo("powershell.exe",
            "-NoProfile -ExecutionPolicy Bypass -File \"" + script + "\"")
        { UseShellExecute = true, WorkingDirectory = RootPath });
        return 0;
    }
}
