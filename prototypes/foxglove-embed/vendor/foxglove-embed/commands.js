/**
 * This file contains type definitions to define the communication protocol between the parent page and the embedded iframe.
 *
 * These type are only meant for internal usage and are bound to change without notice.
 */
export const IframeCapability = {
    parentFetchTransport: "parent-fetch-transport",
    parentOwnedLiveTransport: "parent-owned-live-transport",
    /** @experimental The iframe accepts an aux data source (`set-aux-data-source`). */
    auxDataSource: "aux-data-source",
    /** @experimental The iframe answers `get-playback-state`. */
    playbackState: "playback-state",
    initialSidebars: "initial-sidebars",
};
/**
 * @experimental Features the host opts into on `handshake-ack`. The stable `FoxgloveViewer` sends
 * none, so older and stable hosts never receive these events.
 */
export const HostCapability = {
    playbackStateEvents: "playback-state-events",
    panelClickEvents: "panel-click-events",
    /** The host may attach an aux data source, so the iframe wraps its player chain for it. */
    auxDataSource: "aux-data-source",
};
//# sourceMappingURL=commands.js.map