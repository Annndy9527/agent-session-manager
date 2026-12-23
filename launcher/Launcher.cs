using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

internal static class Launcher {
    const string AppName = "Agent Sessions Manager";

    [STAThread]
    static int Main(string[] args) {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string python = Path.Combine(root, @".venv\Scripts\pythonw.exe");
        bool check = args.Length == 1 && args[0] == "--check";
        try {
            if (!File.Exists(python) || !File.Exists(Path.Combine(root, "main.pyw")))
                throw new FileNotFoundException("找不到 .venv 或 main.pyw，请按 README 创建项目虚拟环境。");
            var start = new ProcessStartInfo(python, "-B -E main.pyw" + (check ? " --check" : "")) {
                WorkingDirectory = root, UseShellExecute = false, CreateNoWindow = true
            };
            using (var process = Process.Start(start)) {
                process.WaitForExit();
                if (process.ExitCode != 0 && !check)
                    MessageBox.Show(@"程序退出异常，请在项目目录运行 .\.venv\Scripts\python.exe -B main.pyw 检查依赖。", AppName);
                return process.ExitCode;
            }
        } catch (Exception error) {
            if (!check) MessageBox.Show(error.Message, AppName);
            return 1;
        }
    }
}
