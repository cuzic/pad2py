"""`ON ERROR <CaseName>`(知見36)の名前付きケースと、`truestep_actions`が実装する
`[Throws("TagName")]`タグ例外クラス(知見73の結線で実際に使われる)を対応付ける。

design/dsl_format_findings.md 知見36で確認済みの通り、PADの名前付きエラーケースは
.NET/Pythonの例外**型**への対応表ではなく、アクションクラスごとに固定された文字列
タグそのもの。`truestep_actions`の各モジュールはこのタグ名と同じクラス名で
`PadActionError`を継承した例外を定義している(`pad_action_lib/errors.py`参照)ため、
`ON ERROR <TagName>`のタグ名がこのクラス名のいずれかと一致する場合に限り、安全に
`except`節の型として使える。

**同じタグ名が複数のアクションファミリーで独立に定義されている場合**(例:
`FileNotFoundError`は`file_actions`/`compression_actions`/`cryptography_actions`に
それぞれ無関係な別クラスとして存在する)、どのファミリーのタグかをDSL側だけから
判別できないため、`except`はそれら全てを含むタプルにする——取りうる全ての実クラスを
安全側に広く捕捉するだけで、架空のクラスを作ることはしない。

未知のタグ名(いずれの`truestep_actions`例外クラスとも一致しない——`Scripting`等、
`truestep_actions`のスコープ外のアクションファミリーが使うタグも含む)は`None`を返す。
呼び出し元(`pad_codegen._generate_guarded`)はこれを「安全に変換できない」の意味で
受け取り、でっち上げた例外型を使わず既存の`# TODO`フォールバックへ倒す。
"""
from __future__ import annotations


# truestep_actions の例外クラスの表。生成のときに truestep_actions(重い依存)を import しないよう、表で持つ。
# tests/test_error_tags_table.py が truestep_actions の実物と一致することを確かめる。
ACTION_MODULES: tuple[str, ...] = (
    'clipboard_actions',
    'cmd_actions',
    'compression_actions',
    'cryptography_actions',
    'database_actions',
    'datetime_actions',
    'excel_actions',
    'file_actions',
    'folder_actions',
    'pdf_actions',
    'powerpoint_actions',
    'text_actions',
    'web_actions',
    'word_actions',
    'xml_actions',
)

KNOWN_ERROR_TAG_REFS: dict[str, tuple[str, ...]] = {
    'ActivateWorksheetError': ('excel_actions.ActivateWorksheetError',),
    'AddPowerPointSlideError': ('powerpoint_actions.AddPowerPointSlideError',),
    'AddPowerPointSlideInvalidPositionError': ('powerpoint_actions.AddPowerPointSlideInvalidPositionError',),
    'AddWorksheetError': ('excel_actions.AddWorksheetError',),
    'AppendCellsError': ('excel_actions.AppendCellsError',),
    'ArchiveExistsInvalidError': ('compression_actions.ArchiveExistsInvalidError',),
    'ArchiveNotFoundError': ('compression_actions.ArchiveNotFoundError',),
    'AttributeNotFoundError': ('xml_actions.AttributeNotFoundError',),
    'ClearCellsError': ('excel_actions.ClearCellsError',),
    'CloseExcelError': ('excel_actions.CloseExcelError',),
    'ClosePowerPointError': ('powerpoint_actions.ClosePowerPointError',),
    'CloseWordError': ('word_actions.CloseWordError',),
    'ColumnNotFoundError': ('excel_actions.ColumnNotFoundError',),
    'ConnectToDataSourceError': ('database_actions.ConnectToDataSourceError',),
    'ConvertElementError': ('xml_actions.ConvertElementError',),
    'CopyExcelWorksheetError': ('excel_actions.CopyExcelWorksheetError',),
    'CopyExcelWorksheetSetNameError': ('excel_actions.CopyExcelWorksheetSetNameError',),
    'CopyFileError': ('file_actions.CopyFileError',),
    'CopyFolderError': ('folder_actions.CopyFolderError',),
    'CountryOrRegionNotFoundError': ('datetime_actions.CountryOrRegionNotFoundError',),
    'CreateFolderError': ('compression_actions.CreateFolderError', 'folder_actions.CreateFolderError',),
    'DecryptTextError': ('cryptography_actions.DecryptTextError',),
    'DecryptToFileError': ('cryptography_actions.DecryptToFileError',),
    'DeleteCellsError': ('excel_actions.DeleteCellsError',),
    'DeleteColumnError': ('excel_actions.DeleteColumnError',),
    'DeleteFileError': ('file_actions.DeleteFileError',),
    'DeleteFolderError': ('folder_actions.DeleteFolderError',),
    'DeletePowerPointSlideError': ('powerpoint_actions.DeletePowerPointSlideError',),
    'DeletePowerPointSlideInvalidPositionError': ('powerpoint_actions.DeletePowerPointSlideInvalidPositionError',),
    'DeletePowerPointSlideNoSlidesError': ('powerpoint_actions.DeletePowerPointSlideNoSlidesError',),
    'DeleteRowError': ('excel_actions.DeleteRowError',),
    'DeleteWorksheetError': ('excel_actions.DeleteWorksheetError',),
    'DirectoryDoesNotExistError': ('web_actions.DirectoryDoesNotExistError',),
    'DirectoryNotFoundError': ('file_actions.DirectoryNotFoundError',),
    'DownloadFromWebError': ('web_actions.DownloadFromWebError',),
    'DpapiDecryptionError': ('cryptography_actions.DpapiDecryptionError',),
    'EmptyAttachmentsError': ('web_actions.EmptyAttachmentsError',),
    'EncryptFileError': ('cryptography_actions.EncryptFileError',),
    'EncryptTextError': ('cryptography_actions.EncryptTextError',),
    'FailedToExtractImagesError': ('pdf_actions.FailedToExtractImagesError',),
    'FailedToExtractNewPDFFileError': ('pdf_actions.FailedToExtractNewPDFFileError',),
    'FailedToExtractTablesError': ('pdf_actions.FailedToExtractTablesError',),
    'FailedToExtractTextError': ('pdf_actions.FailedToExtractTextError',),
    'FailedToMergePDFFilesError': ('pdf_actions.FailedToMergePDFFilesError',),
    'FileNotFoundError': ('compression_actions.FileNotFoundError', 'cryptography_actions.FileNotFoundError', 'file_actions.FileNotFoundError',),
    'FindAndReplaceError': ('word_actions.FindAndReplaceError',),
    'FolderDoesNotExistError': ('pdf_actions.FolderDoesNotExistError',),
    'FolderNotFoundError': ('folder_actions.FolderNotFoundError',),
    'GetCurrentDateTimeError': ('datetime_actions.GetCurrentDateTimeError',),
    'GetEmptyCellError': ('excel_actions.GetEmptyCellError',),
    'GetTableRangeError': ('excel_actions.GetTableRangeError',),
    'InsertColumnError': ('excel_actions.InsertColumnError',),
    'InsertImageWordError': ('word_actions.InsertImageWordError',),
    'InsertRowError': ('excel_actions.InsertRowError',),
    'InvalidArchiveError': ('compression_actions.InvalidArchiveError',),
    'InvalidConnectionStringError': ('database_actions.InvalidConnectionStringError',),
    'InvalidCustomHeaderError': ('web_actions.InvalidCustomHeaderError',),
    'InvalidDestinationFolderError': ('file_actions.InvalidDestinationFolderError', 'folder_actions.InvalidDestinationFolderError',),
    'InvalidDirectoryError': ('file_actions.InvalidDirectoryError',),
    'InvalidFileError': ('compression_actions.InvalidFileError', 'xml_actions.InvalidFileError',),
    'InvalidPageSelectionError': ('pdf_actions.InvalidPageSelectionError',),
    'InvalidPasswordError': ('pdf_actions.InvalidPasswordError',),
    'InvalidRegexError': ('text_actions.InvalidRegexError',),
    'InvalidSourceFolderError': ('file_actions.InvalidSourceFolderError', 'folder_actions.InvalidSourceFolderError',),
    'InvalidXMLError': ('xml_actions.InvalidXMLError',),
    'InvalidXPathError': ('xml_actions.InvalidXPathError',),
    'InvokeWebServiceError': ('web_actions.InvokeWebServiceError',),
    'LauchWordError': ('word_actions.LauchWordError',),
    'LaunchExcelError': ('excel_actions.LaunchExcelError',),
    'LaunchPowerPointError': ('powerpoint_actions.LaunchPowerPointError',),
    'LaunchPowerPointFileNotFoundError': ('powerpoint_actions.LaunchPowerPointFileNotFoundError',),
    'LaunchPowerPointInvalidFileTypeError': ('powerpoint_actions.LaunchPowerPointInvalidFileTypeError',),
    'LaunchWordApplicationError': ('word_actions.LaunchWordApplicationError',),
    'LaunchWordFileNotFoundError': ('word_actions.LaunchWordFileNotFoundError',),
    'LaunchWordInstallationError': ('word_actions.LaunchWordInstallationError',),
    'LaunchWordOpenExistingDocumentError': ('word_actions.LaunchWordOpenExistingDocumentError',),
    'MoveFileError': ('file_actions.MoveFileError',),
    'MoveFolderError': ('folder_actions.MoveFolderError',),
    'MoveSlideError': ('powerpoint_actions.MoveSlideError',),
    'MoveSlideInvalidDestinationPositionError': ('powerpoint_actions.MoveSlideInvalidDestinationPositionError',),
    'MoveSlideInvalidSourcePositionError': ('powerpoint_actions.MoveSlideInvalidSourcePositionError',),
    'MoveSlideSourceNoSlidesError': ('powerpoint_actions.MoveSlideSourceNoSlidesError',),
    'NativeProviderNotAvailable': ('database_actions.NativeProviderNotAvailable',),
    'OpenCmdError': ('cmd_actions.OpenCmdError',),
    'OpenDocumentError': ('excel_actions.OpenDocumentError',),
    'PDFFileDoesNotExistError': ('pdf_actions.PDFFileDoesNotExistError',),
    'PageOutOfBoundsError': ('pdf_actions.PageOutOfBoundsError',),
    'ReadCellFormulaError': ('excel_actions.ReadCellFormulaError',),
    'ReadCellsError': ('excel_actions.ReadCellsError',),
    'ReadFromFileError': ('file_actions.ReadFromFileError',),
    'ReadPowerPointError': ('powerpoint_actions.ReadPowerPointError',),
    'ReadWordError': ('word_actions.ReadWordError',),
    'RenameFolderError': ('folder_actions.RenameFolderError',),
    'RenameWorksheetError': ('excel_actions.RenameWorksheetError',),
    'ResizeColumnsOrRowsError': ('excel_actions.ResizeColumnsOrRowsError',),
    'RetrieveActiveWorksheetError': ('excel_actions.RetrieveActiveWorksheetError',),
    'RetrieveAllWorksheetsError': ('excel_actions.RetrieveAllWorksheetsError',),
    'RetrieveContentsError': ('clipboard_actions.RetrieveContentsError',),
    'RetrieveFirstFreeColumnRowError': ('excel_actions.RetrieveFirstFreeColumnRowError',),
    'RetrieveFirstFreeRowError': ('excel_actions.RetrieveFirstFreeRowError',),
    'RowNotFoundError': ('excel_actions.RowNotFoundError',),
    'SaveExcelError': ('excel_actions.SaveExcelError',),
    'SavePowerPointError': ('powerpoint_actions.SavePowerPointError',),
    'SavePowerPointFormatMismatchError': ('powerpoint_actions.SavePowerPointFormatMismatchError',),
    'SavePowerPointInstanceNullError': ('powerpoint_actions.SavePowerPointInstanceNullError',),
    'SavePowerPointUnsupportedExtensionError': ('powerpoint_actions.SavePowerPointUnsupportedExtensionError',),
    'SavePowerPointUnsupportedFormatError': ('powerpoint_actions.SavePowerPointUnsupportedFormatError',),
    'SaveWordError': ('word_actions.SaveWordError',),
    'SessionClosedError': ('cmd_actions.SessionClosedError',),
    'SetElementError': ('xml_actions.SetElementError',),
    'SqlStatementError': ('database_actions.SqlStatementError',),
    'StartIndexOrLengthOutOfRangeError': ('text_actions.StartIndexOrLengthOutOfRangeError',),
    'TextNotValidDateTimeError': ('text_actions.TextNotValidDateTimeError',),
    'TextNotValidNumberError': ('text_actions.TextNotValidNumberError',),
    'TimeoutExpiredError': ('cmd_actions.TimeoutExpiredError',),
    'UnsupportedFunctionConditionArgumentError': ('text_actions.UnsupportedFunctionConditionArgumentError',),
    'UnzipError': ('compression_actions.UnzipError',),
    'WordInstanceNotInitializedError': ('word_actions.WordInstanceNotInitializedError',),
    'WordOperationOnReadOnlyDocumentError': ('word_actions.WordOperationOnReadOnlyDocumentError',),
    'WorkingDirectoryDoesNotExist': ('cmd_actions.WorkingDirectoryDoesNotExist',),
    'WorksheetAlreadyExistsError': ('excel_actions.WorksheetAlreadyExistsError',),
    'WorksheetNotFoundError': ('excel_actions.WorksheetNotFoundError',),
    'WriteCmdError': ('cmd_actions.WriteCmdError',),
    'WritePowerPointError': ('powerpoint_actions.WritePowerPointError',),
    'WritePowerPointInvalidSlidePositionError': ('powerpoint_actions.WritePowerPointInvalidSlidePositionError',),
    'WritePowerPointNoSlidesError': ('powerpoint_actions.WritePowerPointNoSlidesError',),
    'WriteTextToFileError': ('file_actions.WriteTextToFileError',),
    'WriteToExcelError': ('excel_actions.WriteToExcelError',),
    'WriteWordError': ('word_actions.WriteWordError',),
    'XPathNoElementError': ('xml_actions.XPathNoElementError',),
    'ZipError': ('compression_actions.ZipError',),
}

def resolve_error_tag(tag_name: str) -> tuple[str, ...] | None:
    """`ON ERROR <tag_name>`の`except`節に使う型参照(複数あればタプル全部)。未知なら`None`。

    参照は`"{pad_action_libのモジュール短縮名}.{クラス名}"`の形の文字列(例:
    `"file_actions.CopyFileError"`)——生成コード側で`from truestep_actions import
    file_actions`済みの前提でそのまま埋め込める。既存の`generate_python()`の自動import検出
    (`f"{module_name}." in line`)がこの形をそのまま検出するため、追加のimport機構は不要。
    """
    return KNOWN_ERROR_TAG_REFS.get(tag_name)
