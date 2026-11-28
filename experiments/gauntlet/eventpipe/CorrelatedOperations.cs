using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Windows.Forms;

internal sealed class CorrelatedOperations
{
    private readonly Timer primaryTimer = new Timer { Interval = 450 };
    private readonly Timer foreignTimer = new Timer { Interval = 100 };
    private readonly string ledger;
    private readonly HashSet<string> modes;
    private readonly Action<string> save;
    private readonly Action completed;
    private string primaryValue;
    private string foreignValue;
    private string primaryId;
    private string foreignId;
    private int sequence;
    private int finished;
    private bool primaryQueued;
    private bool foreignQueued;

    internal CorrelatedOperations(Form form, TextBox input, Panel panel, string countFile,
        HashSet<string> modes, Action<string> save, Action completed)
    {
        ledger = countFile + ".operations.tsv";
        this.modes = modes;
        this.save = save;
        this.completed = completed;
        File.WriteAllText(ledger, "");
        var primary = new Button { Name = "btnPrimary", Text = "Primary", Dock = DockStyle.Fill };
        var foreign = new Button { Name = "btnForeign", Text = "Foreign", Left = 130, Top = 48, Width = 100 };
        panel.Controls.Add(primary);
        form.Controls.Add(foreign);
        var primaryOperation = new TextBox { Name = "txtPrimaryOperation", Left = 12, Top = 130, Width = 296 };
        var foreignOperation = new TextBox { Name = "txtForeignOperation", Left = 12, Top = 157, Width = 296 };
        if (modes.Contains("transmitted-ids"))
        {
            form.ClientSize = new System.Drawing.Size(form.ClientSize.Width, 188);
            form.Controls.Add(primaryOperation);
            form.Controls.Add(foreignOperation);
        }
        primary.Click += (_, __) =>
        {
            if (primaryQueued) return;
            primaryId = ReadOperationId(primaryOperation, "op-a");
            if (primaryId == null) return;
            if (modes.Contains("rewrite-operation-id"))
                primaryId = Guid.NewGuid().ToString("N");
            primaryQueued = true;
            primaryValue = input.Text;
            Emit("started", primaryId, "record-a", primaryValue);
            StartWhenBothQueued();
        };
        foreign.Click += (_, __) =>
        {
            if (foreignQueued) return;
            foreignId = ReadOperationId(foreignOperation, "op-b");
            if (foreignId == null) return;
            foreignQueued = true;
            foreignValue = input.Text;
            Emit("started", foreignId, "record-b", foreignValue);
            StartWhenBothQueued();
        };
        primaryTimer.Tick += (_, __) =>
        {
            primaryTimer.Stop();
            var target = modes.Contains("foreign-target") ? "record-b" : "record-a";
            if (!modes.Contains("foreign-only"))
                Commit(primaryId, target, primaryValue, "btnSave#1");
            if (modes.Contains("correlated-duplicate"))
                Commit(primaryId, target, primaryValue, "btnSave#1");
            Finish(primaryId, "record-a");
        };
        foreignTimer.Tick += (_, __) =>
        {
            foreignTimer.Stop();
            Commit(foreignId, "record-b", foreignValue, "btnSave#2");
            Finish(foreignId, "record-b");
        };
        form.Disposed += (_, __) => { primaryTimer.Dispose(); foreignTimer.Dispose(); };
    }

    private string ReadOperationId(TextBox input, string fallback)
    {
        if (!modes.Contains("transmitted-ids"))
            return fallback;
        return Guid.TryParseExact(input.Text, "N", out var parsed) ? parsed.ToString("N") : null;
    }

    private void StartWhenBothQueued()
    {
        if (!primaryQueued || !foreignQueued) return;
        primaryTimer.Start();
        foreignTimer.Start();
    }

    private void Commit(string operation, string target, string value, string button)
    {
        save(button);
        Emit("committed", operation, target, value);
    }

    private void Finish(string operation, string target)
    {
        Emit("finished", operation, target, "");
        if (++finished == 2)
        {
            Emit("batch_finished", "", "", "");
            completed();
        }
    }

    private void Emit(string phase, string operation, string target, string value)
    {
        int number = ++sequence;
        File.AppendAllText(ledger, string.Join("\t", number.ToString(CultureInfo.InvariantCulture),
            phase, operation, target, value.Replace("\\", "\\\\").Replace("\t", "\\t")
                .Replace("\r", "\\r").Replace("\n", "\\n")) + Environment.NewLine);
        GauntletEvents.Log.SaveOperation(number, phase, operation, target, value);
    }
}
