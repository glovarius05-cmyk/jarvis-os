import AppKit
import PDFKit

if CommandLine.arguments.last == "read" {
    guard let doc = PDFDocument(data: FileHandle.standardInput.readDataToEndOfFile()) else { exit(1) }
    print(doc.pageCount)
    print(doc.string ?? "")
} else {
    let frame = NSRect(x: 0, y: 0, width: 800, height: 440)
    let image = NSImage(size: frame.size)
    image.lockFocus()
    NSColor.white.setFill()
    frame.fill()
    let values = ["Магазин: Север", "Чек № 901923", "Дата: 15.12.2026", "ИТОГО 246.00 BYN"]
    for (i, value) in values.enumerated() {
        (value as NSString).draw(at: CGPoint(x: 50, y: 345 - i * 90),
            withAttributes: [.font: NSFont(name: "Arial", size: 42)!, .foregroundColor: NSColor.black])
    }
    image.unlockFocus()
    let bitmap = NSBitmapImageRep(data: image.tiffRepresentation!)!
    let jpeg = CommandLine.arguments.last == "jpeg"
    FileHandle.standardOutput.write(bitmap.representation(using: jpeg ? .jpeg : .png, properties: [:])!)
}
