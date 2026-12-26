module Flowir.Fs.Program

[<EntryPoint>]
let main argv =
    System.Text.Encoding.RegisterProvider(System.Text.CodePagesEncodingProvider.Instance) // Shift_JIS etc.
    Flowir.Actions.Host.main "flowir-fs" (Actions.all @ Extra.all) argv
