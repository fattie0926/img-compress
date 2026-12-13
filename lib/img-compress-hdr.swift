import Foundation
import ImageIO
import CoreImage

// AddImageFromSource preserves the SDR base and resizes its HDR gain map together.
// Never replace the source until encoding and gain-map validation both succeed.
func fail(_ message: String) -> Never {
    fputs("img-compress: \(message)\n", stderr)
    exit(1)
}

let arguments = CommandLine.arguments
guard arguments.count >= 4, let maxSize = Int(arguments[1]),
      let quality = Double(arguments[2]) else { fail("invalid arguments") }

func gainMaps(_ source: CGImageSource) -> [CFString] {
    var types = [kCGImageAuxiliaryDataTypeHDRGainMap]
    if #available(macOS 15.0, *) { types.append(kCGImageAuxiliaryDataTypeISOGainMap) }
    return types.filter { CGImageSourceCopyAuxiliaryDataInfoAtIndex(source, 0, $0) != nil }
}

for path in arguments.dropFirst(3) {
    autoreleasepool {
        let url = URL(fileURLWithPath: path)
        guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
              let type = CGImageSourceGetType(source) else { fail("無法讀取：\(path)") }
        guard CGImageSourceGetCount(source) == 1 else {
            fail("多影格圖片不支援，已保留原檔：\(path)")
        }
        let maps = gainMaps(source)
        let temporary = url.deletingLastPathComponent()
            .appendingPathComponent(".img-compress-\(UUID().uuidString).\(url.pathExtension)")
        defer { try? FileManager.default.removeItem(at: temporary) }
        guard let destination = CGImageDestinationCreateWithURL(temporary as CFURL, type, 1, nil) else {
            fail("無法建立原格式輸出：\(path)")
        }
        var options = (CGImageSourceCopyPropertiesAtIndex(source, 0, nil)
            as? [CFString: Any]) ?? [:]
        options[kCGImageDestinationPreserveGainMap] = true
        options[kCGImageDestinationImageMaxPixelSize] = maxSize
        options[kCGImageDestinationLossyCompressionQuality] = quality / 100
        if let metadata = CGImageSourceCopyMetadataAtIndex(source, 0, nil) {
            options[kCGImageDestinationMetadata] = metadata
            options[kCGImageDestinationMergeMetadata] = true
        }
        CGImageDestinationAddImageFromSource(destination, source, 0, options as CFDictionary)
        guard CGImageDestinationFinalize(destination) else {
            fail("編碼失敗，已保留原檔：\(path)")
        }
        if type as String == "public.jpeg" {
            let repair = Process()
            repair.executableURL = URL(fileURLWithPath: "/usr/bin/env")
            let helper = URL(fileURLWithPath: arguments[0]).deletingLastPathComponent()
                .appendingPathComponent("img-compress-jpeg-hdr.py")
            repair.arguments = ["python3", helper.path, url.path, temporary.path,
                                String(maxSize), String(Int(quality))]
            do { try repair.run(); repair.waitUntilExit() }
            catch { fail("HDR JPEG metadata 保留失敗，已保留原檔：\(error)") }
            guard repair.terminationStatus == 0 else {
                fail("HDR JPEG metadata 保留失敗，已保留原檔：\(path)")
            }
        }
        let privacy = Process()
        privacy.executableURL = URL(fileURLWithPath: "/usr/bin/env")
        let privacyHelper = URL(fileURLWithPath: arguments[0]).deletingLastPathComponent()
            .appendingPathComponent("img-compress-private.py")
        privacy.arguments = ["python3", privacyHelper.path, temporary.path]
        do { try privacy.run(); privacy.waitUntilExit() }
        catch { fail("隱私 metadata 清理失敗，已保留原檔：\(error)") }
        guard privacy.terminationStatus == 0 else {
            fail("隱私 metadata 清理失敗，已保留原檔：\(path)")
        }
        guard let output = CGImageSourceCreateWithURL(temporary as CFURL, nil) else {
            fail("無法讀取壓縮結果，已保留原檔：\(path)")
        }
        let outputMaps = gainMaps(output)
        guard maps.allSatisfy({ expected in outputMaps.contains { $0 == expected } }) else {
            fail("HDR gain map 未保留，已保留原檔：\(path)")
        }
        if !maps.isEmpty {
            guard let originalHDR = CIImage(contentsOf: url, options: [.expandToHDR: true]),
                  let encodedHDR = CIImage(contentsOf: temporary, options: [.expandToHDR: true]),
                  abs(originalHDR.contentHeadroom - encodedHDR.contentHeadroom) < 0.01 else {
                fail("HDR 解碼亮度範圍改變，已保留原檔：\(path)")
            }
        }
        do {
            _ = try FileManager.default.replaceItemAt(url, withItemAt: temporary)
        } catch { fail("無法替換 \(path)：\(error)") }
        print("壓縮完成（保留格式與色彩\(maps.isEmpty ? "" : "、HDR gain map")）：\(path)")
    }
}
