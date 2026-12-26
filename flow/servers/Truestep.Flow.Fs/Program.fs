module Truestep.Flow.Fs.Program

[<EntryPoint>]
let main argv =
    System.Text.Encoding.RegisterProvider(System.Text.CodePagesEncodingProvider.Instance) // Shift_JIS etc.
    Truestep.Flow.Actions.Host.main "truestep-fs" (Actions.all @ Extra.all) argv
