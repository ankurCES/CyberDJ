// Vocal isolation on the Mac's own neural model (AUSoundIsolation). usage: stems in.wav vocals.f32
// in.wav: 44.1 kHz stereo. Output: raw interleaved float32, latency-compensated, same length as the input.
import AVFoundation
func isolate(_ path: String, _ a: AVAudioFramePosition, _ n: AVAudioFramePosition, _ lead: AVAudioFramePosition) throws -> [Float] {
  let f = try AVAudioFile(forReading: URL(fileURLWithPath: path)), fmt = f.processingFormat
  let fx = AVAudioUnitEffect(audioComponentDescription: AudioComponentDescription(componentType: kAudioUnitType_Effect,
    componentSubType: 0x766f6973 /* vois */, componentManufacturer: kAudioUnitManufacturer_Apple, componentFlags: 0, componentFlagsMask: 0))
  let e = AVAudioEngine(), p = AVAudioPlayerNode()
  e.attach(p); e.attach(fx)
  try e.enableManualRenderingMode(.offline, format: fmt, maximumFrameCount: 4096)
  e.connect(p, to: fx, format: fmt); e.connect(fx, to: e.mainMixerNode, format: fmt)
  AudioUnitSetParameter(fx.audioUnit, 0, kAudioUnitScope_Global, 0, 100, 0) // fully wet
  AudioUnitSetParameter(fx.audioUnit, 1, kAudioUnitScope_Global, 0, 0, 0)   // high quality voice
  try e.start()
  let from = max(0, a - lead), pre = a - from
  p.scheduleSegment(f, startingFrame: from, frameCount: AVAudioFrameCount(min(f.length, a + n) - from), at: nil); p.play()
  let skip = Int(pre) + Int((fx.auAudioUnit.latency * fmt.sampleRate).rounded()), want = skip + Int(n)
  var out = [Float](); out.reserveCapacity(want * 2)
  let b = AVAudioPCMBuffer(pcmFormat: e.manualRenderingFormat, frameCapacity: 4096)!
  while out.count < want * 2 {
    guard try e.renderOffline(4096, to: b) == .success, let c = b.floatChannelData else { throw NSError(domain: "render", code: 1) }
    for i in 0..<Int(b.frameLength) { out.append(c[0][i]); out.append(c[1][i]) }
  }
  return Array(out[(skip * 2)..<(want * 2)])
}
let args = CommandLine.arguments
let len = try AVAudioFile(forReading: URL(fileURLWithPath: args[1])).length
let parts = max(1, min(4, Int(len / 441000))), step = len / AVAudioFramePosition(parts) + 1
var res = [[Float]](repeating: [], count: parts); let lock = NSLock()
DispatchQueue.concurrentPerform(iterations: parts) { i in
  let a = AVAudioFramePosition(i) * step
  do { let r = try isolate(args[1], a, min(step, len - a), 88200); lock.lock(); res[i] = r; lock.unlock() }
  catch { FileHandle.standardError.write("stems: \(error)\n".data(using: .utf8)!); exit(1) }
}
FileManager.default.createFile(atPath: args[2], contents: nil)
let h = FileHandle(forWritingAtPath: args[2])!
for r in res { r.withUnsafeBytes { h.write(Data($0)) } }
try h.close()
