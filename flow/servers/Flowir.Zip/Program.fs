module Flowir.Zip.Program

[<EntryPoint>]
let main argv = Flowir.Actions.Host.main "flowir-zip" Actions.all argv
