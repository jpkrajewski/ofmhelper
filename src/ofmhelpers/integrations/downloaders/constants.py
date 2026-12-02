# Copyright (C) 2026 jpkrajewski

import re
from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class DownloadersConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    instagram: str = "instagram.com"
    instagram_login: str = "sessionid"
    fail: str = "fake-fail"
    long: str = "fake-long"
    login: str = "fake-login"
    thumb: str = "fake-thumb"
    long_seconds: float = 20.0
    no_video: str = "No video at this link (a photo post?)"
    login_required: str = (
        "ERROR: [Instagram] fake-login: login required. "
        "Use --cookies-from-browser or --cookies for the authentication"
    )
    site_extractors_only: tuple[str, ...] = ("default", "-generic")
    video_extensions: set[str] = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}
    non_media_suffixes: set[str] = {
        ".json",
        ".description",
        ".vtt",
        ".srt",
        ".jpg",
        ".jpeg",
        ".png",
        ".webp",
    }
    logged_out_hidden: tuple[str, ...] = (
        "empty media response",
        "restricted video",
        "not available",
    )
    login_walls: dict[str, str] = {
        "redirect to login page": (
            "This post needs a login: upload your fresh cookies.txt at /cookies"
        ),
    }
    browser: str = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
    )
    var: re.Pattern[str] = re.compile(r"""\b(\w+)\s*:\s*['"]([^'"]*)['"]""")
    url_key: re.Pattern[str] = re.compile(r"^video_(?:alt_)?url\d*$")
    height: re.Pattern[str] = re.compile(r"(\d{3,4})p")
    chunk: int = 1 << 20
    savers_browser: str = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
    )
    savers_chunk: int = 1 << 20
    savers: tuple[tuple[str, ...], ...] = (
        ("saveinta", "https://saveinta.com"),
        ("snapreels", "https://snapreels.net"),
    )
    dl_host: re.Pattern[str] = re.compile(r"^https://dl\.snapcdn\.app/", re.IGNORECASE)
    token: re.Pattern[str] = re.compile(
        r'k_exp="(\d+)".*?k_token="([a-f0-9]+)"',
        re.DOTALL,
    )
    content_ext: dict[str, str] = {
        "video/mp4": ".mp4",
        "video/webm": ".webm",
        "video/quicktime": ".mov",
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
        "audio/mpeg": ".mp3",
    }
    alphabet: str = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ+/"
    k_exp: str = "1893456000"
    k_expiry_check: str = "1893542400"
    page: str = (
        "<!DOCTYPE html><html><head><title>SnapReels</title></head><body>"
        '<form id="search-form" action=/en method=post>'
        "<input type=text name=q id=s_input></form>"
        '<script>k_url_search="{base}/api/ajaxSearch";k_exp="{exp}",'
        'k_token="{tok}";k_lang="en";k_verifytime=8e3</script>'
        "</body></html>"
    )
    prelude: str = (
        'var _0xc84e=["","split",'
        '"0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ+/",'
        '"slice","indexOf","","",".","pow","reduce","reverse","0"];'
        "function _0xe48c(d,e,f){var g=_0xc84e[2][_0xc84e[1]](_0xc84e[0]);"
        "var h=g[_0xc84e[3]](0,e);var i=g[_0xc84e[3]](0,f);"
        "var j=d[_0xc84e[1]](_0xc84e[0])[_0xc84e[10]]()[_0xc84e[9]]"
        "(function(a,b,c){if(h[_0xc84e[4]](b)!==-1)"
        "return a+=h[_0xc84e[4]](b)*(Math[_0xc84e[8]](e,c))},0);"
        "var k=_0xc84e[0];while(j>0){k=i[j%f]+k;j=(j-(j%f))/f}return k||_0xc84e[11]}"
    )
    eval: str = (
        'eval(function(h,u,n,t,e,r){r="";for(var i=0,len=h.length;i<len;i++)'
        '{var s="";while(h[i]!==n[e]){s+=h[i];i++}for(var j=0;j<n.length;j++)'
        's=s.replace(new RegExp(n[j],"g"),j);'
        "r+=String.fromCharCode(_0xe48c(s,e,10)-t)}return decodeURIComponent(r)}"
        '("__PACKED__","45","__CHARSET__","__OFFSET__","__RADIX__"))'
    )
    charset: str = "DNOBcTIwJ"
    radix: int = 8
    offset: int = 22
    savers_fake_fail: str = "fake-fail"
    carousel: str = "fake-carousel"
    images_first: re.Pattern[str] = re.compile(
        r"instagram\.com/(?:[^/]+/)?p/"
        r"|(?:^|[/.])(?:x|twitter)\.com/"
        r"|pinterest\.|pin\.it/"
        r"|tiktok\.com/.*/photo/",
        re.IGNORECASE,
    )
    saver_post: re.Pattern[str] = re.compile(
        r"instagram\.com/(?:[^/]+/)?(?:p|reels?|tv)/",
        re.IGNORECASE,
    )
    trailing: str = ",;"
    tld: re.Pattern[str] = re.compile(
        r"\.(?:[^\W\d_]{2,}|xn--[a-z0-9-]+)\.?$",
        re.IGNORECASE,
    )
    ipv4: re.Pattern[str] = re.compile(r"\d{1,3}(?:\.\d{1,3}){3}")
    host_end: re.Pattern[str] = re.compile(r"[/?#]")


@lru_cache(maxsize=1)
def downloaders_constants() -> DownloadersConstants:
    return DownloadersConstants()
