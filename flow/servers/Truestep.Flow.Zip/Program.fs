module Truestep.Flow.Zip.Program

[<EntryPoint>]
let main argv = Truestep.Flow.Actions.Host.main "truestep-zip" Actions.all argv
