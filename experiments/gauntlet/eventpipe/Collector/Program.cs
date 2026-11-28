using System.Diagnostics.Tracing;
using System.Text.Json;
using Microsoft.Diagnostics.NETCore.Client;
using Microsoft.Diagnostics.Tracing;

const string provider = "Pad2Py-Gauntlet";
if (args.Length != 1 || !int.TryParse(args[0], out var pid) || pid <= 0)
{
    Console.Error.WriteLine("Usage: Collector <Gauntlet PID>");
    return 2;
}

using var session = new DiagnosticsClient(pid).StartEventPipeSession(
    new EventPipeProvider(provider, EventLevel.Informational), requestRundown: false);
using var source = new EventPipeEventSource(session.EventStream);
source.Dynamic.All += item =>
{
    if (item.ProviderName != provider) return;
    if (item.EventName == "SaveCommitted")
    {
        Emit(new
        {
            kind = "commit",
            count = (int)item.PayloadByName("count"),
            value = (string)item.PayloadByName("value"),
            source = (string)item.PayloadByName("button"),
        });
    }
    else if (item.EventName == "SaveOperation")
    {
        Emit(new
        {
            kind = "correlated",
            sequence = (int)item.PayloadByName("sequence"),
            phase = (string)item.PayloadByName("phase"),
            operation = (string)item.PayloadByName("operation"),
            target = (string)item.PayloadByName("target"),
            value = (string)item.PayloadByName("value"),
        });
    }
};

Emit(new { kind = "ready" });
var collect = Task.Run(() => source.Process());
var command = Task.Run(Console.ReadLine);
if (await Task.WhenAny(collect, command) != command || await command != "stop")
{
    Console.Error.WriteLine("Collection ended without an explicit stop");
    return 1;
}

session.Stop();
await collect;
Emit(new { kind = "finished", lost = source.EventsLost });
return source.EventsLost == 0 ? 0 : 1;

static void Emit(object item) => Console.WriteLine(JsonSerializer.Serialize(item));
