/// Entry point shared by every Truestep Flow server executable:
///   <exe> [journal options]   run the MCP server on stdio
///   <exe> catalog             print the capability catalog JSON to stdout
/// Journal options (the call journal is on by default):
///   --journal-dir <path>              journal directory (default: $XDG_STATE_HOME/truestep/journal/<server>)
///   --instance <name>                 another instance of the same server: the directory becomes <server>.<name>
///   --journal=none                    no journal: actions that need a callId are not registered
///   --journal-retention-days <n>      how long recorded calls are kept (default 7)
///   --journal-allow-volatile          accept a RAM-backed file system (tests only)
///   --journal-allow-short-retention   accept a retention under one day (tests only)
module Truestep.Flow.Actions.Host

open System
open System.Text
open System.Text.RegularExpressions
open Microsoft.Extensions.DependencyInjection
open Microsoft.Extensions.Hosting
open Microsoft.Extensions.Logging
open Truestep.Flow.Actions.Dsl
open Truestep.Flow.Actions.Store
open Truestep.Flow.Actions.Runtime

type private Parsed =
    { Dir: string option
      Instance: string option
      NoJournal: bool
      RetentionDays: float option
      AllowVolatile: bool
      AllowShort: bool }

let private parse (argv: string[]) : Result<Parsed, string> =
    let rec go (p: Parsed) (rest: string list) =
        match rest with
        | [] -> Ok p
        | "--journal=none" :: t -> go { p with NoJournal = true } t
        | "--journal-allow-volatile" :: t -> go { p with AllowVolatile = true } t
        | "--journal-allow-short-retention" :: t -> go { p with AllowShort = true } t
        | "--journal-dir" :: v :: t -> go { p with Dir = Some v } t
        | "--instance" :: v :: t ->
            if Regex.IsMatch(v, "^[a-z0-9_-]+$") then go { p with Instance = Some v } t else Error(sprintf "--instance must match [a-z0-9_-]+, got '%s'" v)
        | "--journal-retention-days" :: v :: t ->
            match Double.TryParse(v, Globalization.NumberStyles.Float, Globalization.CultureInfo.InvariantCulture) with
            | true, d when d > 0.0 -> go { p with RetentionDays = Some d } t
            | _ -> Error(sprintf "--journal-retention-days needs a positive number, got '%s'" v)
        | x :: _ -> Error(sprintf "unknown argument '%s'" x)
    go { Dir = None; Instance = None; NoJournal = false; RetentionDays = None; AllowVolatile = false; AllowShort = false } (List.ofArray argv)

/// Run a server. `ioFor` lets a test host replace the journal's file I/O (the shipped servers pass `None`).
let runWith (serverName: string) (actions: Action list) (argv: string[]) (ioFor: (Journal.IJournalIo -> Journal.IJournalIo) option) (tweak: Journal.Options -> Journal.Options) : int =
    match argv with
    | [| "catalog" |] ->
        Console.OutputEncoding <- UTF8Encoding(false)
        Console.Out.Write(Catalog.toJson (Catalog.catalog actions) + "\n")
        0
    | _ ->
    match parse argv with
    | Error m ->
        eprintfn "%s: %s\nusage: %s [catalog] [--journal-dir <path>] [--instance <name>] [--journal=none] [--journal-retention-days <n>] [--journal-allow-volatile] [--journal-allow-short-retention]" serverName m serverName
        2
    | Ok p ->
        let id = if serverName.StartsWith "truestep-" then serverName.Substring 9 else serverName
        let server = match p.Instance with Some i -> id + "." + i | None -> id
        // `none` registers only actions that never use the journal (the others cannot be made safe without it).
        let actions = if p.NoJournal then actions |> List.filter (fun a -> not (requiresCallId a)) else actions
        let opened =
            if p.NoJournal then Ok(IdempotencyStore() :> ICallStore, (fun () -> null), ignore)
            else
                try
                    let d = Journal.defaultOptions server
                    let io = match ioFor with Some f -> f d.Io | None -> d.Io
                    let opts =
                        { d with
                            Dir = defaultArg p.Dir d.Dir
                            RetentionDays = defaultArg p.RetentionDays d.RetentionDays
                            AllowVolatile = p.AllowVolatile
                            AllowShortRetention = p.AllowShort
                            CatalogJson = Catalog.toJson (Catalog.catalog actions)
                            Io = io }
                        |> tweak
                    let j = Journal.Journal.Open opts
                    Ok(j :> ICallStore, (fun () -> (j :> ICallStore).Facts), (fun () -> (j :> IDisposable).Dispose()))
                with Journal.JournalError m -> Error m
        match opened with
        | Error m ->
            eprintfn "%s: the call journal cannot be used: %s" serverName m
            1
        | Ok(store, facts, dispose) ->
            let builder = Host.CreateApplicationBuilder()
            // stdout is the protocol channel: all logs to stderr.
            builder.Logging.ClearProviders() |> ignore
            builder.Logging.SetMinimumLevel(LogLevel.Warning).AddConsole(fun o -> o.LogToStandardErrorThreshold <- LogLevel.Trace) |> ignore
            let server =
                builder.Services
                    .AddMcpServer(fun o -> o.ServerInfo <- ModelContextProtocol.Protocol.Implementation(Name = serverName, Version = "0.1.0"))
                    .WithStdioServerTransport()
                    .WithTools(McpAdapter.tools store actions)
            if not (isNull (facts ())) then
                server.WithMessageFilters(fun f -> f.AddOutgoingFilter(McpAdapter.initializeMetaFilter facts) |> ignore) |> ignore
            try builder.Build().Run()
            finally dispose ()
            0

let run (serverName: string) (actions: Action list) (argv: string[]) (ioFor: (Journal.IJournalIo -> Journal.IJournalIo) option) : int =
    runWith serverName actions argv ioFor id

let main (serverName: string) (actions: Action list) (argv: string[]) : int = run serverName actions argv None
