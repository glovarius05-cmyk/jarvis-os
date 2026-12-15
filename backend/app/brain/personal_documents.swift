// Local-only bridge. All user input and output travels through pipes, never arguments or files.
import Foundation
import CoreGraphics
import CoreText
import ImageIO
import Vision

struct Line: Encodable {
    let text: String
    let confidence: Float
}

func recognize(_ input: Data) throws -> Data {
    let options = [kCGImageSourceShouldCache: false] as CFDictionary
    guard let source = CGImageSourceCreateWithData(input as CFData, options),
          let kind = CGImageSourceGetType(source) as String?,
          ["public.jpeg", "public.png"].contains(kind),
          CGImageSourceGetCount(source) == 1,
          let meta = CGImageSourceCopyPropertiesAtIndex(source, 0, options) as? [CFString: Any],
          let width = meta[kCGImagePropertyPixelWidth] as? Int,
          let height = meta[kCGImagePropertyPixelHeight] as? Int,
          width > 0, height > 0, width <= 24_000_000 / height else { exit(2) }
    let thumbnail: [CFString: Any] = [
        kCGImageSourceCreateThumbnailFromImageAlways: true,
        kCGImageSourceCreateThumbnailWithTransform: true, // Apply EXIF orientation before OCR.
        kCGImageSourceThumbnailMaxPixelSize: 3072,
        kCGImageSourceShouldCacheImmediately: true
    ]
    guard let image = CGImageSourceCreateThumbnailAtIndex(source, 0, thumbnail as CFDictionary),
          CGImageSourceGetStatusAtIndex(source, 0) == .statusComplete else { exit(2) }

    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = false
    let supported = try request.supportedRecognitionLanguages()
    request.recognitionLanguages = ["ru-RU", "en-US", "pl-PL"].filter(supported.contains)
    try VNImageRequestHandler(cgImage: image, options: [:]).perform([request])
    // Cash registers frequently print a label and its price in two separated columns.
    var rows: [[VNRecognizedTextObservation]] = []
    for part in (request.results ?? []).sorted(by: { $0.boundingBox.midY > $1.boundingBox.midY }).prefix(600) {
        let box = part.boundingBox
        if let first = rows.last?.first?.boundingBox,
           abs(first.midY - box.midY) < 0.45 * min(first.height, box.height) {
            rows[rows.count - 1].append(part)
        } else {
            rows.append([part])
        }
    }
    let lines = rows.map { row -> Line in
        let words = row.sorted { $0.boundingBox.minX < $1.boundingBox.minX }.compactMap { $0.topCandidates(1).first }
        return Line(text: String(words.map(\.string).joined(separator: " ").prefix(350)),
                    confidence: words.map(\.confidence).min() ?? 0)
    }
    return try JSONEncoder().encode(lines)
}

struct Quote: Decodable {
    struct Item: Decodable {
        let name, quantity, price, total: String
    }
    let client, currency, total: String
    let items: [Item]
}

func pdf(_ input: Data) throws -> Data {
    let quote = try JSONDecoder().decode(Quote.self, from: input)
    let bytes = NSMutableData()
    var paper = CGRect(x: 0, y: 0, width: 595, height: 842)
    guard let sink = CGDataConsumer(data: bytes),
          let ctx = CGContext(consumer: sink, mediaBox: &paper, nil) else { exit(1) }
    let ink = CGColor(red: 0.07, green: 0.16, blue: 0.20, alpha: 1)
    let accent = CGColor(red: 0, green: 0.37, blue: 0.34, alpha: 1)
    let muted = CGColor(red: 0.30, green: 0.38, blue: 0.42, alpha: 1)
    let hairline = CGColor(red: 0.84, green: 0.88, blue: 0.89, alpha: 1)
    let white = CGColor(gray: 1, alpha: 1)

    func style(_ s: String, _ size: CGFloat, _ bold: Bool, _ color: CGColor) -> NSAttributedString {
        let font = CTFontCreateWithName((bold ? "Arial-BoldMT" : "ArialMT") as CFString, size, nil)
        return NSAttributedString(string: s, attributes: [
            NSAttributedString.Key(kCTFontAttributeName as String): font,
            NSAttributedString.Key(kCTForegroundColorAttributeName as String): color
        ])
    }
    func text(_ value: String, _ x: CGFloat, _ y: CGFloat, _ size: CGFloat = 11,
              bold: Bool = false, color: CGColor? = nil, right: Bool = false) {
        let line = CTLineCreateWithAttributedString(style(value, size, bold, color ?? ink))
        let offset = right ? CGFloat(CTLineGetTypographicBounds(line, nil, nil, nil)) : 0
        ctx.textPosition = CGPoint(x: x - offset, y: 842 - y)
        CTLineDraw(line, ctx)
    }
    func wrap(_ s: String, _ width: Double) -> [String] {
        let value = style(s, 11, false, ink)
        let layout = CTTypesetterCreateWithAttributedString(value)
        var lines: [String] = []
        var start = 0
        while start < value.length {
            let length = CTTypesetterSuggestLineBreak(layout, start, width)
            guard length > 0 else { exit(1) }
            lines.append(value.attributedSubstring(from: NSRange(location: start, length: length)).string)
            start += length
        }
        return lines
    }
    func band(_ y: CGFloat, _ height: CGFloat, _ color: CGColor) {
        ctx.setFillColor(color)
        ctx.fill(CGRect(x: 40, y: 842 - y - height, width: 515, height: height))
    }
    var page = 0
    var y: CGFloat = 0
    func beginPage() {
        page += 1
        ctx.beginPDFPage(nil)
        ctx.setFillColor(white)
        ctx.fill(paper)
        text("Смета", 40, 67, 28, bold: true)
        text("Валюта: \(quote.currency)", 555, 65, 12, bold: true, color: accent, right: true)
        y = 95
        if !quote.client.isEmpty {
            for line in wrap("Заказчик: " + quote.client, 510) {
                text(line, 40, y, color: muted)
                y += 15
            }
        }
        y += 12
        band(y, 29, ink)
        text("Работы и материалы", 49, y + 19, 10, bold: true, color: white)
        text("Кол-во", 326, y + 19, 10, bold: true, color: white, right: true)
        text("Цена", 431, y + 19, 10, bold: true, color: white, right: true)
        text("Сумма", 546, y + 19, 10, bold: true, color: white, right: true)
        text("Смета   /   \(page)", 555, 803, 10, color: muted, right: true)
        y += 29
    }
    beginPage()
    for item in quote.items {
        let lines = wrap(item.name, 166)
        let height = CGFloat(lines.count) * 15 + 18
        if y + height > 699 {
            ctx.endPDFPage()
            beginPage()
        }
        for (i, line) in lines.enumerated() {
            text(line, 49, y + 21 + CGFloat(i * 15))
        }
        text(item.quantity, 326, y + 21, 10, right: true)
        text(item.price, 431, y + 21, 10, right: true)
        text(item.total, 546, y + 21, 11, bold: true, right: true)
        y += height
        band(y, 0.6, hairline)
    }
    band(y + 18, 44, accent)
    text("Итого", 49, y + 46, 15, bold: true, color: white)
    text("\(quote.total) \(quote.currency)", 546, y + 46, 15, bold: true, color: white, right: true)
    ctx.endPDFPage()
    ctx.closePDF()
    return bytes as Data
}

do {
    let input = FileHandle.standardInput.readDataToEndOfFile()
    let result: Data
    switch CommandLine.arguments.last {
    case "ocr": result = try recognize(input)
    case "pdf": result = try pdf(input)
    default: exit(1)
    }
    FileHandle.standardOutput.write(result)
} catch {
    exit(1)
}
