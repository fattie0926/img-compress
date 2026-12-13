# img-compress

在 Mac 上壓縮部落格圖片，清除拍攝資訊，並在副檔名變更時更新 Markdown 連結。預設保留 JPEG 與 HEIF 的色彩描述檔和可辨識的 iPhone HDR gain map。圖片全程在本機處理。

> **會覆寫原圖。** 轉檔成功後會刪除舊格式的圖片。腳本會備份有改動的文章，圖片請先另存一份。`-o` 只保留格式。

## 交給 AI agent

把下面這段貼給能在 Mac 上執行指令的 agent 即可。第一次只安裝和測試。

> 請下載 https://github.com/fattie0926/img-compress ，閱讀 README.md 和 AGENTS.md，檢查我的 Mac 是否具備相依工具，完成安裝並在暫存資料夾測試。不要處理我的照片或文章。完成後告訴我工具的完整路徑和測試結果。

之後可以指定一篇文章，例如「用 img-compress 壓縮這篇文章的圖片。先備份原圖，保留 HDR 和透明背景，確認文章裡的圖片連結都能開啟。」

## 安裝與測試

使用 macOS、近期的 Xcode Command Line Tools（含 Swift 和 macOS SDK）、Python 3、ImageMagick 7 和 ExifTool。以下指令使用 Homebrew 安裝圖片工具。如果缺少開發工具，先執行 `xcode-select --install` 並完成安裝。

```sh
brew install imagemagick exiftool
git clone https://github.com/fattie0926/img-compress.git "$HOME/.local/share/img-compress"
cd "$HOME/.local/share/img-compress"
./img-compress --help
python3 -B -m unittest -v
```

測試會自行產生暫存圖片。確認測試沒有跳過。請保留完整的 `lib/`，主程式會從自己的所在目錄載入它。

## 使用方式

壓縮時先選 **`-f`（單張）或 `-a`（整個資料夾的第一層）**，兩者不能同時使用。再依需要加上 `-o`、`-sdr`，也可以兩個都加。

依照上面的安裝方式，先在終端機進入**文章所在的資料夾**，再執行以下指令，讓這個終端機可以直接使用 `img-compress`。

```sh
export PATH="$HOME/.local/share/img-compress:$PATH"
```

| 參數 | 用途 | 指令範例 |
| --- | --- | --- |
| `-f <檔案路徑>` | 只壓縮指定的一張圖。路徑含空格時請加引號 | `img-compress -f "images/封面 01.heic"` |
| `-a` | 壓縮目前資料夾裡所有 JPG、JPEG、PNG、HEIC、HEIF 圖片，不含子資料夾 | `img-compress -a` |
| `-o` | 保留原始格式，例如讓 PNG 保留透明背景。**仍會覆寫原圖** | `img-compress -f logo.png -o` |
| `-sdr`、`--sdr` | 轉為 SDR / sRGB，預設輸出 JPG。搭配 `-o` 可保留原始格式 | `img-compress -f photo.heic -sdr` |
| `-h`、`--help`、`-help` | 顯示使用說明，不處理圖片 | `img-compress --help` |

例如，`img-compress -a -o` 會壓縮目前資料夾的圖片，讓每張圖維持原格式。`img-compress -f photo.heic -sdr -o` 則只處理 `photo.heic`，轉成 SDR 後仍存為 HEIC。

### 預設輸出格式

| 來源 | 預設處理 |
| --- | --- |
| JPG、JPEG | 維持格式，以品質 72 重新編碼。若結果沒有更小，沿用原影像再清除個人資訊 |
| HEIC、HEIF | 使用 macOS ImageIO 重新編碼，維持格式 |
| PNG | 轉為 JPG，透明處填白。需要透明度時加 `-o` |

- 長邊目標上限為 1600 px。JPEG 沿用原影像時可能超過這個尺寸。
- 預設 JPEG / HEIF 流程會驗證可辨識的 HDR gain map 和解碼亮度範圍。驗證失敗會保留該張原圖。`-sdr` 不保留 HDR。
- 清理目標包含 GPS、拍攝時間、相機型號、作者和註解。檔名與照片內容仍可能透露個人資訊。
- `-a` 不進入子目錄。副檔名改變時，腳本會從**執行指令的目錄**往下搜尋 `.md`、`.mdx`，更新能以相對路徑解析到該圖的 Markdown 連結、HTML/JSX `src` 和 Obsidian 嵌入，並留下 `.bak-時間戳記` 備份。遠端網址與絕對路徑不會更新。
- 例如文章為 `index.md`，圖片為 `images/cover.png`，請在 `index.md` 那層執行 `img-compress -f images/cover.png`。從 `images/` 執行就找不到上層文章。
- 遇到同名 JPG 會停止。批次中已完成的變更不會自動還原。
