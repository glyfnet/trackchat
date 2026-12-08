"""Tables and columns the plugin reads or writes (spec §6.2, NFR-10).

Grows with each task that touches a new column. If any is missing the
server runs read-only and names what is missing.
"""

STATS = ("ID", "UUID", "rb_local_deleted", "usn", "rb_local_usn", "updated_at")

REQUIRED: dict[str, tuple[str, ...]] = {
    "agentRegistry": ("registry_id", "int_1"),
    "djmdProperty": ("DBVersion",),
    "djmdContent": (
        *STATS,
        "FolderPath",
        "FileNameL",
        "Title",
        "ArtistID",
        "AlbumID",
        "GenreID",
        "BPM",
        "Length",
        "TrackNo",
        "BitRate",
        "Commnt",
        "FileType",
        "Rating",
        "ReleaseYear",
        "RemixerID",
        "LabelID",
        "OrgArtistID",
        "KeyID",
        "StockDate",
        "ColorID",
        "DJPlayCount",
        "ImagePath",
        "SampleRate",
        "DiscNo",
        "ComposerID",
        "Analysed",
        "DateCreated",
        "ISRC",
        "ServiceID",
    ),
    "djmdArtist": (*STATS, "Name"),
    "djmdAlbum": (*STATS, "Name", "AlbumArtistID"),
    "djmdGenre": (*STATS, "Name"),
    "djmdLabel": (*STATS, "Name"),
    "djmdKey": (*STATS, "ScaleName"),
    "djmdColor": (*STATS, "Commnt"),
    "djmdMyTag": (*STATS, "Seq", "Name", "Attribute", "ParentID"),
    "djmdSongMyTag": (*STATS, "MyTagID", "ContentID", "TrackNo"),
    "djmdPlaylist": (*STATS, "Seq", "Name", "Attribute", "ParentID", "SmartList"),
    "djmdSongPlaylist": (*STATS, "PlaylistID", "ContentID", "TrackNo"),
    "djmdCue": (*STATS, "ContentID", "Kind"),
    "djmdHistory": (*STATS, "Name", "DateCreated"),
    "djmdSongHistory": (*STATS, "HistoryID", "ContentID"),
}
