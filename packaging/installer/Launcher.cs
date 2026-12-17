using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Text.RegularExpressions;
using System.Windows.Forms;

[assembly: AssemblyTitle("LabelPrint Studio")]
[assembly: AssemblyProduct("LabelPrint Studio")]

internal static class Launcher
{
    // Match Windows' argv parsing rules for backslashes before a quote.
    private static string Quote(string arg)
    {
        return "\"" + Regex.Replace(arg, "(\\\\*)(\"|$)", "$1$1$2")
                             .Replace("\"", "\\\"") + "\"";
    }

    [STAThread]
    private static int Main(string[] args)
    {
        try
        {
            string root = AppDomain.CurrentDomain.BaseDirectory;
            string data = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                                       "LabelPrintStudio", "data");
            string arguments = Quote(Path.Combine(root, "run.py")) + " --data " + Quote(data);
            if (args.Length == 1 && Path.GetExtension(args[0]).Equals(".ddl", StringComparison.OrdinalIgnoreCase))
                arguments += " --open " + Quote(Path.GetFullPath(args[0]));
            else if (args.Length != 0)
                throw new ArgumentException("Select a DLabel (.ddl) file.");

            var start = new ProcessStartInfo(Path.Combine(root, "python", "pythonw.exe"), arguments)
            {
                WorkingDirectory = root,
                UseShellExecute = false,
                CreateNoWindow = true
            };
            using (Process.Start(start)) { }
            return 0;
        }
        catch (Exception ex)
        {
            MessageBox.Show(ex.Message, "LabelPrint Studio", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
