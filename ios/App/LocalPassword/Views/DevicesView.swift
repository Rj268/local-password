import LocalPasswordKit
import SwiftUI

/// Manage devices: the other devices this vault syncs with, each with Remove.
struct DevicesView: View {
    @Environment(AppModel.self) private var model
    @State private var removing: PeerDevice?
    @State private var removingLocked: String?
    @State private var removedNote: String?

    var body: some View {
        Form {
            Section {
                VStack(alignment: .leading, spacing: 2) {
                    Text(model.thisDeviceTitle)
                    Text("This device, where you are now").font(.subheadline).foregroundStyle(.secondary)
                }
                ForEach(model.knownDevices ?? []) { peer in
                    row(AppModel.deviceTitle(peer.device, kind: peer.kind), lastChange(peer.written)) { removing = peer }
                }
                ForEach(model.syncLocked, id: \.self) { device in
                    row(AppModel.deviceTitle(device, kind: ""),
                        String(localized: "Uses another passphrase, so its passwords are not read.")) { removingLocked = device }
                }
                if let empty = emptyText {
                    Text(empty).foregroundStyle(.secondary)
                }
            } footer: {
                VStack(alignment: .leading, spacing: 4) {
                    Text("The devices this vault syncs with. Remove one you no longer use, such as a phone you reset or reinstalled. Your passwords stay. Your other devices drop it the next time they sync.")
                    if let removedNote {
                        Text(removedNote)
                    }
                }
            }
        }
        .navigationTitle("Manage devices")
        .accessibilityIdentifier("manageDevices")
        .alert(
            removing.map { Text("Remove \(AppModel.deviceTitle($0.device, kind: $0.kind))?") } ?? Text(verbatim: ""),
            isPresented: Binding(get: { removing != nil }, set: { if !$0 { removing = nil } }),
            presenting: removing
        ) { peer in
            Button("Cancel", role: .cancel) { removing = nil }
            Button("Remove", role: .destructive) {
                let title = AppModel.deviceTitle(peer.device, kind: peer.kind)
                model.removeDevice(peer)
                removedNote = String(localized: "\(title) was removed. Your other devices drop it the next time they sync.")
                removing = nil
            }
        } message: { _ in
            Text("Its copy is deleted from this iPhone, and your other devices drop it the next time they sync. Your passwords stay. If that device is still in use, it comes back after its next change. To stop a lost device from syncing, change your passphrase.")
        }
        .alert(
            removingLocked.map { Text("Remove \(AppModel.deviceTitle($0, kind: ""))?") } ?? Text(verbatim: ""),
            isPresented: Binding(get: { removingLocked != nil }, set: { if !$0 { removingLocked = nil } }),
            presenting: removingLocked
        ) { device in
            Button("Cancel", role: .cancel) { removingLocked = nil }
            Button("Remove", role: .destructive) {
                removingLocked = nil
                Task { removedNote = await model.removeLockedDevice(device) }
            }
        } message: { _ in
            Text("Its file in the sync folder opens with another passphrase, such as the one this vault had before. Remove deletes that file. Your passwords here stay. If that device is still in use, it writes its file again the next time it syncs.")
        }
    }

    private func row(_ title: String, _ detail: String, remove: @escaping () -> Void) -> some View {
        HStack {
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                Text(detail).font(.subheadline).foregroundStyle(.secondary)
            }
            Spacer()
            Button("Remove", role: .destructive, action: remove)
                .buttonStyle(.borderless)
                .accessibilityLabel(Text("Remove \(title)"))
        }
    }

    private var emptyText: String? {
        if !model.isSyncing {
            return String(localized: "Sync is off. Turn on Sync over Wi-Fi or choose a sync folder to sync with your other devices.")
        }
        guard let devices = model.knownDevices else {
            return String(localized: "Sync has not run yet since this vault was unlocked. Check again in a moment.")
        }
        return devices.isEmpty && model.syncLocked.isEmpty
            ? String(localized: "No other device has synced with this vault yet.") : nil
    }

    private func lastChange(_ written: String) -> String {
        let formatter = ISO8601DateFormatter()
        guard let date = formatter.date(from: written) else { return String(localized: "Last change: unknown") }
        return String(localized: "Last change \(date.formatted(date: .abbreviated, time: .shortened))")
    }
}
