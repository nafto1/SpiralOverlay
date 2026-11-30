using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("SpiralOverlay")]
[assembly: AssemblyProduct("SpiralOverlay")]

internal static class PortableLauncher
{
    private const string Title = "SpiralOverlay";

    [STAThread]
    private static int Main()
    {
        var folder = Path.Combine(Path.GetTempPath(), "SpiralOverlay-" + Guid.NewGuid().ToString("N"));
        try
        {
            ExtractBundle(folder);
            var start = new ProcessStartInfo
            {
                FileName = Path.Combine(folder, "python.exe"),
                Arguments = "-I -B app\\overlay.py",
                WorkingDirectory = folder,
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardError = true,
            };
            start.EnvironmentVariables["TCL_LIBRARY"] = Path.Combine(folder, "tcl", "tcl8.6");
            start.EnvironmentVariables["TK_LIBRARY"] = Path.Combine(folder, "tcl", "tk8.6");

            using (var python = Process.Start(start))
            {
                var error = python.StandardError.ReadToEnd().Trim();
                python.WaitForExit();
                if (python.ExitCode != 0)
                    throw new InvalidOperationException(error.Length == 0
                        ? "The app closed unexpectedly (exit code " + python.ExitCode + ")."
                        : error);
                return 0;
            }
        }
        catch (Exception error)
        {
            MessageBox.Show(error.Message, Title, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
        finally
        {
            CleanUp(folder);
        }
    }

    private static void ExtractBundle(string folder)
    {
        var root = Path.GetFullPath(folder) + Path.DirectorySeparatorChar;
        using (var data = Assembly.GetExecutingAssembly().GetManifestResourceStream("SpiralOverlay.bundle"))
        using (var bundle = new ZipArchive(data, ZipArchiveMode.Read))
        {
            foreach (var entry in bundle.Entries)
            {
                var destination = Path.GetFullPath(Path.Combine(folder, entry.FullName));
                if (!destination.StartsWith(root, StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("Invalid path in the bundled app.");
                Directory.CreateDirectory(Path.GetDirectoryName(destination));
                entry.ExtractToFile(destination);
            }
        }
    }

    private static void CleanUp(string folder)
    {
        var path = Path.GetFullPath(folder);
        var temp = Path.GetFullPath(Path.GetTempPath()).TrimEnd(Path.DirectorySeparatorChar);
        if (!string.Equals(Path.GetDirectoryName(path), temp, StringComparison.OrdinalIgnoreCase)
            || !Path.GetFileName(path).StartsWith("SpiralOverlay-", StringComparison.Ordinal)
            || !Directory.Exists(path))
            return;

        try
        {
            Directory.Delete(path, true);
        }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
    }
}
