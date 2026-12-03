// Renders a storyboard JSON into an H.264 MP4 and a PNG poster, using macOS AVFoundation (no extra installs).
//   swiftc -O scripts/video/render.swift -o /tmp/render && /tmp/render board.json docs/media/demo.mp4 docs/media/demo-poster.png
import Foundation
import AVFoundation
import CoreGraphics
import CoreText
import ImageIO
import UniformTypeIdentifiers

struct Line: Decodable { let t: String; let c: String?; let b: Bool? }
struct Scene: Decodable { let dur: Double; let step: String?; let caption: String?; let sub: String?; let lines: [Line]; let poster: Bool? }
struct Board: Decodable { let w: Int; let h: Int; let fps: Int; let scenes: [Scene] }

let args = CommandLine.arguments
let board = try! JSONDecoder().decode(Board.self, from: Data(contentsOf: URL(fileURLWithPath: args[1])))
let outURL = URL(fileURLWithPath: args[2]); let posterURL = URL(fileURLWithPath: args[3])
try? FileManager.default.removeItem(at: outURL)
let W = board.w, H = board.h

func color(_ hex: String) -> CGColor {
  var v: UInt64 = 0; Scanner(string: hex.replacingOccurrences(of: "#", with: "")).scanHexInt64(&v)
  return CGColor(red: CGFloat((v >> 16) & 255) / 255, green: CGFloat((v >> 8) & 255) / 255, blue: CGFloat(v & 255) / 255, alpha: 1)
}
func font(_ name: String, _ size: CGFloat) -> CTFont { CTFontCreateWithName(name as CFString, size, nil) }
func draw(_ ctx: CGContext, _ s: String, _ f: CTFont, _ c: CGColor, _ x: CGFloat, _ yTop: CGFloat) {
  let attr = NSAttributedString(string: s, attributes: [kCTFontAttributeName as NSAttributedString.Key: f, kCTForegroundColorAttributeName as NSAttributedString.Key: c])
  let line = CTLineCreateWithAttributedString(attr)
  ctx.textPosition = CGPoint(x: x, y: CGFloat(H) - yTop - CTFontGetAscent(f))
  CTLineDraw(line, ctx)
}

func render(_ sc: Scene) -> CGImage {
  let ctx = CGContext(data: nil, width: W, height: H, bitsPerComponent: 8, bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.noneSkipFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue)!
  // page background and caption band
  ctx.setFillColor(color("#0b1f1b")); ctx.fill(CGRect(x: 0, y: 0, width: W, height: H))
  let band: CGFloat = 132
  ctx.setFillColor(color("#00463c")); ctx.fill(CGRect(x: 0, y: CGFloat(H) - band, width: CGFloat(W), height: band))
  if let st = sc.step { draw(ctx, st, font("Helvetica-Bold", 20), color("#9fe3cf"), 48, 22) }
  if let cap = sc.caption { draw(ctx, cap, font("Helvetica-Bold", 36), color("#ffffff"), 48, 50) }
  if let sub = sc.sub { draw(ctx, sub, font("Helvetica", 21), color("#d6efe8"), 48, 96) }
  // terminal window
  let tx: CGFloat = 40, ty: CGFloat = band + 24, tw = CGFloat(W) - 80, th = CGFloat(H) - ty - 28
  let rect = CGRect(x: tx, y: CGFloat(H) - ty - th, width: tw, height: th)
  ctx.setFillColor(color("#101418")); ctx.addPath(CGPath(roundedRect: rect, cornerWidth: 12, cornerHeight: 12, transform: nil)); ctx.fillPath()
  ctx.setFillColor(color("#1d2429")); ctx.fill(CGRect(x: tx, y: CGFloat(H) - ty - 34, width: tw, height: 34).insetBy(dx: 6, dy: 0))
  for (i, c) in ["#ff5f57", "#febc2e", "#28c840"].enumerated() {
    ctx.setFillColor(color(c)); ctx.fillEllipse(in: CGRect(x: tx + 18 + CGFloat(i) * 22, y: CGFloat(H) - ty - 23, width: 12, height: 12))
  }
  draw(ctx, "job-agent  —  python3 scripts/demo.py", font("Menlo", 15), color("#8a969e"), tx + 96, ty + 8)
  var y = ty + 50
  for l in sc.lines {
    draw(ctx, l.t, font((l.b ?? false) ? "Menlo-Bold" : "Menlo-Regular", 18), color(l.c ?? "#d7dde1"), tx + 24, y)
    y += 25
  }
  return ctx.makeImage()!
}

func buffer(_ img: CGImage, _ pool: CVPixelBufferPool) -> CVPixelBuffer {
  var pb: CVPixelBuffer?; CVPixelBufferPoolCreatePixelBuffer(nil, pool, &pb)
  CVPixelBufferLockBaseAddress(pb!, [])
  let ctx = CGContext(data: CVPixelBufferGetBaseAddress(pb!), width: W, height: H, bitsPerComponent: 8, bytesPerRow: CVPixelBufferGetBytesPerRow(pb!), space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.noneSkipFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue)!
  ctx.draw(img, in: CGRect(x: 0, y: 0, width: W, height: H))
  CVPixelBufferUnlockBaseAddress(pb!, [])
  return pb!
}

let writer = try! AVAssetWriter(outputURL: outURL, fileType: .mp4)
let input = AVAssetWriterInput(mediaType: .video, outputSettings: [AVVideoCodecKey: AVVideoCodecType.h264, AVVideoWidthKey: W, AVVideoHeightKey: H,
  AVVideoCompressionPropertiesKey: [AVVideoAverageBitRateKey: 450_000, AVVideoProfileLevelKey: AVVideoProfileLevelH264HighAutoLevel]])
let adaptor = AVAssetWriterInputPixelBufferAdaptor(assetWriterInput: input, sourcePixelBufferAttributes: [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA, kCVPixelBufferWidthKey as String: W, kCVPixelBufferHeightKey as String: H])
writer.add(input); writer.startWriting(); writer.startSession(atSourceTime: .zero)
var frame: Int64 = 0
let fps = Int32(board.fps)
for sc in board.scenes {
  let img = render(sc)
  if sc.poster ?? false, let dest = CGImageDestinationCreateWithURL(posterURL as CFURL, UTType.png.identifier as CFString, 1, nil) {
    CGImageDestinationAddImage(dest, img, nil); CGImageDestinationFinalize(dest)
  }
  let pb = buffer(img, adaptor.pixelBufferPool!)
  let n = max(1, Int(sc.dur * Double(board.fps) + 0.5))
  for _ in 0..<n {
    while !input.isReadyForMoreMediaData { usleep(1000) }
    adaptor.append(pb, withPresentationTime: CMTime(value: frame, timescale: fps)); frame += 1
  }
}
input.markAsFinished()
let sem = DispatchSemaphore(value: 0); writer.finishWriting { sem.signal() }; sem.wait()
print("frames \(frame), seconds \(Double(frame) / Double(fps)), status \(writer.status.rawValue)")
