import { ParentFetchBridge } from "./ParentFetchBridge.js";
import { ParentTransportBridge } from "./ParentTransportBridge.js";
import { capabilityStatus } from "./capabilityStatus.js";
import { IframeCapability, } from "./commands.js";
/**
 * Strongly typed EventTarget.
 */
const TypedEventTarget = EventTarget;
const DEFAULT_SERVER = "https://embed.foxglove.dev/";
const DEFAULT_LAYOUT_STORAGE_KEY = "foxglove.default-layout";
const PENDING_CAPABILITIES = Object.freeze({
    parentOwnedLiveTransport: "pending",
    initialSidebars: "pending",
});
/**
 * Equivalent to Promise.withResolvers() which is a relatively newer API that may not be available
 * in all browsers.
 */
function promiseWithResolvers() {
    let resolve;
    let reject;
    const promise = new Promise((res, rej) => {
        resolve = res;
        reject = rej;
    });
    return { promise, resolve: resolve, reject: reject };
}
/**
 * A class that manages an iframe that contains the Foxglove app.
 */
export class FoxgloveViewer extends TypedEventTarget {
    /** The iframe element that contains the Foxglove app. */
    #iframe;
    /** The URL where the Foxglove app is hosted. */
    #server;
    #orgSlug;
    #initialSidebars;
    /** Whether the frame is ready to receive commands. */
    #isReady = false;
    #isReadyPromise;
    /** Latest commands that have been queued to be executed when the frame is ready. */
    #latestCommands = {
        dataSource: undefined,
        selectLayout: undefined,
        keybindings: undefined,
    };
    /**
     * If a layout export request has been made, this holds the promise that will be resolved when a
     * response is received from the embed
     */
    #getLayoutPromise;
    /** Maps auto-generated custom keybinding IDs to user-provided handlers. */
    #customKeybindingHandlers = new Map();
    /** Whether the frame has been destroyed. */
    #isDestroyed = false;
    #capabilities = PENDING_CAPABILITIES;
    #parentFetchTransportAvailable = false;
    #parentFetchBridge;
    #parentTransportBridge;
    constructor(options) {
        super();
        const { parent, src, orgSlug, initialDataSource, initialLayout, initialLayoutParams, colorScheme = "auto", embeddedViewer, keybindings, initialSidebars, } = options;
        this.#orgSlug = orgSlug;
        this.#initialSidebars = initialSidebars;
        this.#isReadyPromise = promiseWithResolvers();
        const srcUrl = src ?? DEFAULT_SERVER;
        // Validate the server URL.
        try {
            this.#server = new URL(srcUrl);
        }
        catch {
            throw new Error(`[FoxgloveViewer] Invalid server URL: ${srcUrl}`);
        }
        // Add embeddedViewer parameter to the URL, if provided.
        if (embeddedViewer != undefined) {
            this.#server.searchParams.set("embeddedViewer", embeddedViewer);
        }
        // Register event listener for messages from the iframe.
        window.addEventListener("message", this.#handleMessage);
        if (initialDataSource) {
            this.setDataSource(initialDataSource);
        }
        if (initialLayout != undefined && initialLayoutParams == undefined) {
            this.setLayoutData(initialLayout);
        }
        if (initialLayoutParams != undefined) {
            this.selectLayout(initialLayoutParams);
        }
        if (keybindings != undefined) {
            this.setKeybindings(keybindings);
        }
        // Create the iframe element.
        this.#iframe = document.createElement("iframe");
        this.#iframe.src = this.#server.href;
        this.#iframe.title = "Foxglove";
        // keyboard-map is required so the iframe can use navigator.keyboard.getLayoutMap()
        // to detect the user's keyboard layout for correct shortcut handling.
        this.#iframe.allow = "cross-origin-isolated; keyboard-map *";
        this.#iframe.style.width = "100%";
        this.#iframe.style.height = "100%";
        this.#iframe.style.border = "none";
        this.setColorScheme(colorScheme);
        parent.appendChild(this.#iframe);
    }
    /** Set the data source of the Foxglove app. */
    setDataSource(dataSource) {
        this.#latestCommands.dataSource = dataSource;
        if (this.#isReady) {
            this.#postDataSource(dataSource);
        }
    }
    /**
     * Load a layout from the local storage or create a new layout and save it to the local storage if
     * no layout with the same storage key is found or if the `force` parameter is true. If no layout is provided,
     * the default layout will be used.
     *
     * @example
     * ```
     * // Load a layout stored using "layout-a" storage key. If no layout with the same storage key is found,
     * //a new layout will be created and saved to the local storage.
     * window
     *   .showOpenFilePicker({
     *     multiple: false,
     *     types: [
     *       {
     *         description: ".json",
     *         accept: {
     *           "application/json": [".json"],
     *         },
     *       },
     *     ],
     *   })
     *   .then(async (handles) => {
     *     const file = await handles[0]!.getFile();
     *     const layoutData = JSON.parse(await file.text());
     *     viewer.selectLayout({
     *       storageKey: "layout-a",
     *       opaqueLayout: layoutData,
     *     });
     *   });
     * ```
     */
    selectLayout(params) {
        this.#queueCommand({
            type: "select-layout",
            payload: params,
        });
    }
    /**
     * Retrieve the currently configured layout from the embedded viewer.
     *
     * @returns A Promise that resolves with an opaque JavaScript object representing the current
     * layout. This can be used as the `opaqueLayout` property of `SelectLayoutParams`.
     */
    async getLayout() {
        if (!this.#getLayoutPromise) {
            this.#getLayoutPromise = promiseWithResolvers();
            // Since this function is async, we can await isReadyPromise and then use postCommand directly instead of queueCommand
            await this.#isReadyPromise.promise;
            this.#postCommand({ type: "get-layout" });
        }
        return await this.#getLayoutPromise.promise;
    }
    /**
     * Set the layout of the embedded viewer. The layout data is an opaque JavaScript object, which
     * should be parsed from a JSON layout file that was exported from the Foxglove app.
     *
     * @example
     * ```
     * // Load a layout from a JSON file
     * window
     *   .showOpenFilePicker({
     *     multiple: false,
     *     types: [
     *       {
     *         description: ".json",
     *         accept: {
     *           "application/json": [".json"],
     *         },
     *       },
     *     ],
     *   })
     *   .then(async (handles) => {
     *     const file = await handles[0]!.getFile();
     *     const layoutData = JSON.parse(await file.text());
     *     viewer.setLayoutData(layoutData);
     *   });
     * ```
     * @deprecated Use `selectLayout` instead
     */
    setLayoutData(layout) {
        this.selectLayout({
            storageKey: DEFAULT_LAYOUT_STORAGE_KEY,
            opaqueLayout: layout,
            force: true,
        });
    }
    /**
     * Customize keybinding configuration for this viewer instance.
     *
     * Custom keybindings take priority over the viewer's default bindings. If multiple keybindings
     * share the same key, the first one in the list wins and the rest are ignored. Each call fully
     * replaces the previous configuration. Calling with an empty array restores the viewer's default
     * keybindings and clears all custom keybindings.
     *
     * @example
     *   viewer.setKeybindings([
     *     // Register a keybinding to trigger a custom function
     *     {
     *       key: "s",
     *       modifiers: ["Control", "Shift"],
     *       handler: () => {
     *         console.log("Custom keybinding triggered: take-snapshot");
     *       },
     *     },
     *     // Configure the "p" key to trigger the "player.togglePlayback" command
     *     {
     *       key: "p",
     *       command: "player.togglePlayback",
     *     },
     *     // Suppress a built-in keybinding
     *     {
     *       key: "[",
     *       command: "noop",
     *     },
     *   ]);
     *
     *   // Restore the viewer's default keybindings
     *   viewer.setKeybindings([]);
     *
     */
    setKeybindings(keybindings) {
        const serialized = this.#serializeKeybindings(keybindings);
        this.#queueCommand({
            type: "set-keybinding-config",
            payload: serialized,
        });
    }
    /**
     * Seek playback to the given absolute time. Behaves as if the user had clicked the playback bar
     * to seek. The time must be an absolute timestamp (e.g. seconds since epoch), not a duration or
     * relative offset.
     *
     * If the viewer is not ready or the current data source does not support seeking, this is a
     * no-op. Out-of-range values are clamped to the time range of the current data source.
     *
     * @param time - An absolute {@link Time} object (`{ sec, nsec }`) or an absolute timestamp as a
     *   number of seconds (e.g. epoch seconds).
     */
    seekPlayback(time) {
        if (!this.#isReady) {
            return;
        }
        this.#postCommand({
            type: "seek-playback",
            payload: typeof time === "number" ? fromSec(time) : time,
        });
    }
    /**
     * Start or resume playback.
     *
     * If the viewer is not ready or the current data source does not support playback control, this
     * is a no-op.
     */
    startPlayback() {
        if (!this.#isReady) {
            return;
        }
        this.#postCommand({ type: "start-playback" });
    }
    /**
     * Pause playback.
     *
     * If the viewer is not ready or the current data source does not support playback control, this
     * is a no-op.
     */
    pausePlayback() {
        if (!this.#isReady) {
            return;
        }
        this.#postCommand({ type: "pause-playback" });
    }
    /**
     * Play until the given absolute time, then pause. This is useful for step-forward operations
     * where panels need to receive all intermediate messages rather than a jump-seek.
     *
     * If the viewer is not ready or the current data source does not support playback control, this
     * is a no-op. Out-of-range values are clamped to the time range of the current data source.
     *
     * Note: The target time must be ahead of the current playback position. If the target time is at
     * or before the current position, this method does nothing (no error, no movement).
     *
     * Note: For some data sources (e.g., live connections), native `playUntil` may not be supported.
     * In these cases, the behavior may silently fall back to a simple seek, meaning panels will not
     * receive intermediate messages between the current position and the target time.
     *
     * @param time - An absolute {@link Time} object (`{ sec, nsec }`) or an absolute timestamp as a
     *   number of seconds (e.g. epoch seconds).
     */
    playUntil(time) {
        if (!this.#isReady) {
            return;
        }
        this.#postCommand({
            type: "play-until",
            payload: {
                time: typeof time === "number" ? fromSec(time) : time,
            },
        });
    }
    /** Whether the frame is ready to receive commands. */
    isReady() {
        return this.#isReady;
    }
    /** Features the current iframe makes available to this embedding host. */
    getCapabilities() {
        return this.#capabilities;
    }
    /**
     * @internal Hook for subclasses: compute the capabilities reported to the host from the
     * capability list in the iframe's handshake request (`undefined` for iframes that predate
     * capability reporting).
     */
    createCapabilities(iframeCapabilities) {
        return {
            parentOwnedLiveTransport: capabilityStatus(iframeCapabilities, IframeCapability.parentOwnedLiveTransport),
            initialSidebars: capabilityStatus(iframeCapabilities, IframeCapability.initialSidebars),
        };
    }
    /**
     * @internal Hook for subclasses: runs on every iframe handshake with the capabilities just
     * computed by `createCapabilities`. Returns extra fields and transferables to send on
     * `handshake-ack`.
     */
    onHandshake(_capabilities) {
        return { payload: {}, transfer: [] };
    }
    /**
     * @internal Hook for subclasses: handle an iframe event the stable class does not handle (the
     * experimental ones). Receives the raw message data, so a subclass validates it. Returns
     * whether the event was handled; unhandled events are logged.
     */
    handleExperimentalIframeEvent(_event) {
        return false;
    }
    /** @internal Hook for subclasses: post a command to the iframe. */
    postCommand(message, transfer = []) {
        this.#postCommand(message, transfer);
    }
    /** Destroy the frame. This will remove the iframe from the DOM and stop listening for messages. */
    destroy() {
        this.#isDestroyed = true;
        this.#parentFetchBridge?.close();
        this.#parentFetchBridge = undefined;
        this.#parentTransportBridge?.close();
        this.#parentTransportBridge = undefined;
        this.#iframe.remove();
        window.removeEventListener("message", this.#handleMessage);
    }
    /** Whether the frame has been destroyed. */
    isDestroyed() {
        return this.#isDestroyed;
    }
    /**
     * Change the color scheme used by the frame. When set to "auto", the color scheme is inherited
     * from the containing page.
     */
    setColorScheme(colorScheme) {
        this.#iframe.style.colorScheme = colorScheme === "auto" ? "inherit" : colorScheme;
    }
    /**
     * Converts the public flat `Keybinding[]` into the internal wire format
     * (`SerializedKeybindingConfig`) for postMessage, decomposing keybindings
     * into overrides and custom shortcuts.
     *
     * - `CommandKeybinding` (non-noop) becomes a `ShortcutOverride`
     * - `HandlerKeybinding` becomes a `SerializedCustomShortcut` with a stored handler
     * - `CommandKeybinding` with `"noop"` becomes a `SerializedCustomShortcut` with
     *   no stored handler — it claims the key slot to suppress defaults
     *
     * Handler keybindings are serialized before noop keybindings so that handlers
     * win conflicts over noop suppressions.
     */
    #serializeKeybindings(keybindings) {
        this.#customKeybindingHandlers.clear();
        const overrides = [];
        const handlerCustom = [];
        const noopCustom = [];
        for (const kb of keybindings) {
            const binding = { key: kb.key, modifiers: kb.modifiers };
            const prefix = [...(kb.modifiers ?? []), kb.key].join("+");
            if ("handler" in kb) {
                const id = `${prefix}-${crypto.randomUUID()}`;
                this.#customKeybindingHandlers.set(id, kb.handler);
                handlerCustom.push({ id, binding });
            }
            else if (kb.command === "noop") {
                const id = `noop-${prefix}-${crypto.randomUUID()}`;
                noopCustom.push({ id, binding });
            }
            else {
                overrides.push({ id: kb.command, binding });
            }
        }
        return {
            overrides,
            custom: [...handlerCustom, ...noopCustom],
        };
    }
    /**
     * Queue a command to be executed when the frame is ready.
     *
     * Some command types are excluded -- these are either deprecated or are sent from other points in
     * the component lifecycle.
     */
    #queueCommand(command) {
        // Always store the latest command even if the iframe is already ready. This allows us to
        // re-send the commands after the user switches orgs. https://github.com/foxglove/app/pull/10412
        switch (command.type) {
            case "select-layout":
                this.#latestCommands.selectLayout = command;
                break;
            case "set-keybinding-config":
                this.#latestCommands.keybindings = command;
                break;
        }
        if (this.#isReady) {
            this.#postCommand(command);
        }
    }
    /** Post a command message to the Foxglove app. */
    #postCommand(message, transfer = []) {
        if (this.#isDestroyed) {
            console.warn("[FoxgloveViewer] Unable to post command. Frame has been destroyed.");
            return;
        }
        assert(this.#iframe.contentWindow, "Invariant: iframe should be loaded.");
        this.#iframe.contentWindow.postMessage(message, this.#server.origin, transfer);
    }
    #postDataSource(dataSource) {
        const prepared = this.#prepareDataSource(dataSource);
        if (prepared.dataSource == undefined) {
            return;
        }
        this.#postCommand({
            type: "set-data-source",
            payload: prepared.dataSource,
            parentTransport: prepared.parentTransport,
            parentFetchTransport: prepared.parentFetchTransport,
        }, [
            ...(prepared.parentTransport ? [prepared.parentTransport.port] : []),
            ...(prepared.parentFetchTransport ? [prepared.parentFetchTransport.port] : []),
        ]);
    }
    #prepareDataSource(dataSource) {
        this.#parentFetchBridge?.close();
        this.#parentFetchBridge = undefined;
        this.#parentTransportBridge?.close();
        this.#parentTransportBridge = undefined;
        if (dataSource.type === "remote-data-loader") {
            if (typeof dataSource.transport !== "function") {
                this.#dispatchError("[FoxgloveViewer] Parent-owned remote data loader requires a transport function.");
                return {};
            }
            if (!this.#parentFetchTransportAvailable) {
                this.#dispatchError("[FoxgloveViewer] Parent-owned fetch transport is not supported by this iframe.");
                return {};
            }
            const { transport, ...source } = dataSource;
            const bridge = new ParentFetchBridge(transport);
            this.#parentFetchBridge = bridge;
            return {
                dataSource: { ...source, transport: "parent" },
                parentFetchTransport: { port: bridge.port },
            };
        }
        if (isParentLiveSource(dataSource)) {
            if (this.#capabilities.parentOwnedLiveTransport !== "available") {
                this.#dispatchError("[FoxgloveViewer] Parent-owned live transport is not supported by this iframe.");
                return {};
            }
            const { transport, ...source } = dataSource;
            const bridge = new ParentTransportBridge(transport);
            this.#parentTransportBridge = bridge;
            return {
                dataSource: { ...source, transport: "parent" },
                parentTransport: { id: crypto.randomUUID(), port: bridge.port },
            };
        }
        return { dataSource };
    }
    /** Handle a message from the Foxglove app. */
    #handleMessage = (message) => {
        const originUrl = new URL(message.origin);
        if (message.source !== this.#iframe.contentWindow || originUrl.origin !== this.#server.origin) {
            // Ignore messages from other sources.
            return;
        }
        if (this.#isDestroyed) {
            console.warn("[FoxgloveViewer] Unable to handle message. Frame has been destroyed.");
            return;
        }
        switch (message.data.type) {
            case "foxglove-origin-request":
                this.#postCommand({ type: "origin-ack" });
                break;
            case "foxglove-handshake-request": {
                this.#isReady = true;
                this.#isReadyPromise.resolve();
                const capabilities = Object.freeze(this.createCapabilities(message.data.capabilities));
                this.#capabilities = capabilities;
                this.#parentFetchTransportAvailable =
                    message.data.capabilities?.includes(IframeCapability.parentFetchTransport) === true;
                const initialDataSource = this.#latestCommands.dataSource;
                const prepared = initialDataSource ? this.#prepareDataSource(initialDataSource) : undefined;
                const extras = this.onHandshake(capabilities);
                this.#postCommand({
                    type: "handshake-ack",
                    payload: {
                        orgSlug: this.#orgSlug,
                        initialDataSource: prepared?.dataSource,
                        parentFetchTransport: prepared?.parentFetchTransport,
                        initialParentTransport: prepared?.parentTransport,
                        initialLayoutParams: this.#latestCommands.selectLayout?.payload,
                        initialKeybindingsConfig: this.#latestCommands.keybindings?.payload,
                        initialSidebars: this.#initialSidebars,
                        ...extras.payload,
                    },
                }, [
                    ...(prepared?.parentTransport ? [prepared.parentTransport.port] : []),
                    ...(prepared?.parentFetchTransport ? [prepared.parentFetchTransport.port] : []),
                    ...extras.transfer,
                ]);
                this.dispatchEvent(new CustomEvent("capabilities", {
                    detail: this.#capabilities,
                }));
                break;
            }
            case "foxglove-handshake-complete":
                this.dispatchEvent(new Event("ready"));
                break;
            case "foxglove-error":
                this.#dispatchError(message.data.payload);
                break;
            case "foxglove-layout-data":
                if (this.#getLayoutPromise) {
                    this.#getLayoutPromise.resolve(message.data.payload);
                    this.#getLayoutPromise = undefined;
                }
                else {
                    console.warn("[FoxgloveViewer] Received layout but getLayout was not called.");
                }
                break;
            case "foxglove-keybinding-triggered": {
                const handler = this.#customKeybindingHandlers.get(message.data.payload.keybindingId);
                handler?.();
                break;
            }
            default:
                if (!this.handleExperimentalIframeEvent(message.data)) {
                    console.warn("[FoxgloveViewer] Unhandled message type:", message.data);
                }
                break;
        }
    };
    #dispatchError(message) {
        this.dispatchEvent(new CustomEvent("error", {
            detail: message,
        }));
    }
}
/**
 * Convert a floating point number of seconds to a Time object.
 */
function fromSec(value) {
    let sec = Math.trunc(value);
    let nsec = Math.round((value - sec) * 1e9);
    sec += Math.trunc(nsec / 1e9);
    nsec %= 1e9;
    return { sec, nsec };
}
function isParentLiveSource(dataSource) {
    return dataSource.type === "live" && typeof dataSource.transport === "function";
}
function assert(condition, message = "no additional info provided") {
    // oxlint-disable-next-line typescript/strict-boolean-expressions
    if (!condition) {
        throw new Error("Assertion Error: " + message);
    }
}
//# sourceMappingURL=FoxgloveViewer.js.map