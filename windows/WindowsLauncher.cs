using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Threading;
using System.Windows.Forms;

internal static class WindowsLauncher
{
    [STAThread]
    private static void Main()
    {
        using (var gate = new Mutex(false, "Local\\PeraGram.Windows.v2.3"))
        {
            bool owns;
            try { owns = gate.WaitOne(0); }
            catch (AbandonedMutexException) { owns = true; }
            if (!owns) return;
            try { Launch(); }
            catch (Exception error)
            {
                MessageBox.Show(error.Message, "PeraGram", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
            finally { gate.ReleaseMutex(); }
        }
    }

    private static void Launch()
    {
        string local = Environment.GetEnvironmentVariable("LOCALAPPDATA");
        if (String.IsNullOrWhiteSpace(local))
            local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        string state = Path.Combine(local, "CopiaTelegram");
        string app = Path.Combine(state, "PeraGram-Windows-v2.3");
        Directory.CreateDirectory(state);
        if (!File.Exists(Path.Combine(app, "instalado")))
        {
            string staging = Path.Combine(state, "instalacao-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(staging);
            using (Stream payload = Assembly.GetExecutingAssembly().GetManifestResourceStream("CopiaTelegram.payload"))
            using (var zip = new ZipArchive(payload, ZipArchiveMode.Read))
                zip.ExtractToDirectory(staging);
            File.WriteAllText(Path.Combine(staging, "instalado"), "1");
            Directory.Move(staging, app);
        }

        var start = new ProcessStartInfo
        {
            FileName = Path.Combine(app, "pythonw.exe"),
            Arguments = "-E -s -B \"" + Path.Combine(app, "app.pyw") + "\"",
            WorkingDirectory = app,
            UseShellExecute = false,
        };
        start.EnvironmentVariables["TCL_LIBRARY"] = "tcl/tcl8.6";
        start.EnvironmentVariables["TK_LIBRARY"] = "tcl/tk8.6";
        string distribution = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
        start.EnvironmentVariables["COPIA_TELEGRAM_DEPLOY_CONFIG"] = Path.Combine(distribution, "telegram-app.json");
        using (Process process = Process.Start(start)) process.WaitForExit();
    }
}
