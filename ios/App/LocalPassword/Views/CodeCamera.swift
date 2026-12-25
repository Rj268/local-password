import AVFoundation
import ImageIO
import SwiftUI
import Vision

/// The camera's picture, and the text of each QR code it sees. Nothing is recorded or kept.
struct CodeCamera: UIViewRepresentable {
    let onText: (String) -> Void

    /// False in the Simulator, which has no camera.
    static var isAvailable: Bool { AVCaptureDevice.default(for: .video) != nil }

    func makeCoordinator() -> Reader { Reader(onText: onText) }

    func makeUIView(context: Context) -> CameraView {
        let view = CameraView()
        view.previewLayer?.videoGravity = .resizeAspectFill
        view.previewLayer?.session = context.coordinator.session
        context.coordinator.start()
        return view
    }

    func updateUIView(_ view: CameraView, context: Context) {
        context.coordinator.onText = onText
    }

    static func dismantleUIView(_ view: CameraView, coordinator: Reader) {
        coordinator.stop()
    }

    final class CameraView: UIView {
        override class var layerClass: AnyClass { AVCaptureVideoPreviewLayer.self }
        var previewLayer: AVCaptureVideoPreviewLayer? { layer as? AVCaptureVideoPreviewLayer }
    }

    final class Reader: NSObject, AVCaptureMetadataOutputObjectsDelegate {
        let session = AVCaptureSession()
        var onText: (String) -> Void
        /// Starting and stopping the camera takes a moment, so it is done away from the screen's thread.
        private let queue = DispatchQueue(label: "app.localpassword.camera")

        init(onText: @escaping (String) -> Void) {
            self.onText = onText
        }

        func start() {
            queue.async { [self] in
                guard session.inputs.isEmpty, let camera = AVCaptureDevice.default(for: .video),
                      let input = try? AVCaptureDeviceInput(device: camera), session.canAddInput(input) else { return }
                let output = AVCaptureMetadataOutput()
                session.beginConfiguration()
                session.addInput(input)
                if session.canAddOutput(output) {
                    session.addOutput(output)
                    output.setMetadataObjectsDelegate(self, queue: .main)
                    if output.availableMetadataObjectTypes.contains(.qr) { output.metadataObjectTypes = [.qr] }
                }
                session.commitConfiguration()
                session.startRunning()
            }
        }

        func stop() {
            onText = { _ in }
            queue.async { [session] in session.stopRunning() }
        }

        func metadataOutput(_ output: AVCaptureMetadataOutput, didOutput objects: [AVMetadataObject],
                            from connection: AVCaptureConnection) {
            for case let code as AVMetadataMachineReadableCodeObject in objects {
                if let text = code.stringValue { onText(text) }
            }
        }
    }
}

/// Reads the QR codes in a picture, on this iPhone.
enum QrPicture {
    /// The codes' texts, or nil when the data is not a picture.
    static func texts(in data: Data) -> [String]? {
        guard let source = CGImageSourceCreateWithData(data as CFData, nil),
              let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else { return nil }
        let request = VNDetectBarcodesRequest()
        request.symbologies = [.qr]
        try? VNImageRequestHandler(cgImage: image).perform([request])
        return (request.results ?? []).compactMap(\.payloadStringValue)
    }
}
