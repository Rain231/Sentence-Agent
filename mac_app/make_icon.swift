import AppKit
import Foundation

guard CommandLine.arguments.count >= 2 else {
    fputs("usage: make_icon.swift <output.png>\n", stderr)
    exit(1)
}

let outputPath = CommandLine.arguments[1]
let canvas = NSImage(size: NSSize(width: 1024, height: 1024))
canvas.lockFocus()

let background = NSBezierPath(
    roundedRect: NSRect(x: 48, y: 48, width: 928, height: 928),
    xRadius: 220,
    yRadius: 220
)
let gradient = NSGradient(colors: [
    NSColor(calibratedRed: 0.31, green: 0.27, blue: 0.90, alpha: 1),
    NSColor(calibratedRed: 0.23, green: 0.51, blue: 0.96, alpha: 1),
])!
gradient.draw(in: background, angle: -45)

let bubble = NSBezierPath(
    roundedRect: NSRect(x: 210, y: 250, width: 604, height: 500),
    xRadius: 112,
    yRadius: 112
)
NSColor.white.withAlphaComponent(0.96).setFill()
bubble.fill()

let tail = NSBezierPath()
tail.move(to: NSPoint(x: 340, y: 300))
tail.line(to: NSPoint(x: 280, y: 190))
tail.line(to: NSPoint(x: 470, y: 280))
tail.close()
NSColor.white.withAlphaComponent(0.96).setFill()
tail.fill()

let attributes: [NSAttributedString.Key: Any] = [
    .font: NSFont.systemFont(ofSize: 300, weight: .heavy),
    .foregroundColor: NSColor(calibratedRed: 0.28, green: 0.28, blue: 0.86, alpha: 1),
]
let text = NSAttributedString(string: "Aa", attributes: attributes)
let textSize = text.size()
text.draw(at: NSPoint(
    x: (1024 - textSize.width) / 2,
    y: (1024 - textSize.height) / 2 + 70
))

canvas.unlockFocus()

guard let tiff = canvas.tiffRepresentation,
      let bitmap = NSBitmapImageRep(data: tiff),
      let png = bitmap.representation(using: .png, properties: [:]) else {
    fputs("failed to render icon\n", stderr)
    exit(1)
}
try png.write(to: URL(fileURLWithPath: outputPath))
