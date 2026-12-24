# 候補のヘルパー(リポジトリに入れる前に VM の Python で .NET と比べる)
def _unresolved_vb_expr(m): raise RuntimeError("STOP " + m)
def _vb_path_filename(path):
    import ntpath
    if path is None:
        return None
    return ntpath.basename(path)
def _vb_path_ext(path, info=False):
    if path is None:
        return None
    for i in range(len(path) - 1, -1, -1):
        ch = path[i]
        if ch == ".":
            return path[i:] if info or i != len(path) - 1 else ""
        if ch in "\\/" or (info and ch == ":"):
            break
    return ""
def _vb_path_stem(path):
    name = _vb_path_filename(path)
    if name is None:
        return None
    i = name.rfind(".")
    return name if i < 0 else name[:i]
def _net_file_info(path):
    full = _vb_full_path(path)
    if _vb_path_filename(full) != _vb_path_filename(path):
        _unresolved_vb_expr("FileInfo whose Name differs from the file name of its full path")
    return full
