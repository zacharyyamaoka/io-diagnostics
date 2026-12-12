function errorMessage(err) {
    return err instanceof Error ? err.message : "Unknown parent transport error";
}
function transferableData(data) {
    if (typeof data === "string") {
        return { data, transfer: [] };
    }
    if (data instanceof ArrayBuffer) {
        return { data, transfer: [data] };
    }
    const buffer = data.buffer.slice(data.byteOffset, data.byteOffset + data.byteLength);
    return { data: buffer, transfer: [buffer] };
}
/** Owns the parent half of one iframe transport channel. */
export class ParentTransportBridge {
    port;
    #parentPort;
    #connection;
    #factory;
    #closed = false;
    #connectionGeneration = 0;
    constructor(factory) {
        this.#factory = factory;
        const channel = new MessageChannel();
        this.port = channel.port2;
        channel.port1.onmessage = this.#handleMessage;
        channel.port1.start();
        this.#parentPort = channel.port1;
    }
    close() {
        if (this.#closed) {
            return;
        }
        this.#closed = true;
        this.#connectionGeneration++;
        this.#connection?.close();
        this.#connection = undefined;
        this.#parentPort.close();
    }
    #handleMessage = (event) => {
        if (this.#closed) {
            return;
        }
        switch (event.data.type) {
            case "connect":
                this.#connect(event.data.url, event.data.protocols);
                break;
            case "send":
                this.#connection?.send(event.data.data);
                break;
            case "close":
                this.#connectionGeneration++;
                this.#connection?.close();
                this.#connection = undefined;
                this.#parentPort.postMessage({
                    type: "close",
                    code: 1000,
                    reason: "Viewer closed the connection",
                    wasClean: true,
                });
                break;
        }
    };
    #connect(url, protocols) {
        this.#connectionGeneration++;
        const generation = this.#connectionGeneration;
        this.#connection?.close();
        this.#connection = undefined;
        const postIfCurrent = (message, transfer = []) => {
            if (!this.#closed && generation === this.#connectionGeneration) {
                this.#parentPort.postMessage(message, transfer);
            }
        };
        try {
            this.#connection = this.#factory({
                url,
                protocols,
                onOpen: (protocol) => {
                    postIfCurrent({ type: "open", protocol });
                },
                onMessage: (data) => {
                    const transferable = transferableData(data);
                    postIfCurrent({ type: "message", data: transferable.data }, transferable.transfer);
                },
                onError: (error) => {
                    postIfCurrent({ type: "error", message: error.message });
                },
                onClose: (event) => {
                    postIfCurrent({ type: "close", ...event });
                },
            });
        }
        catch (err) {
            postIfCurrent({ type: "error", message: errorMessage(err) });
            postIfCurrent({ type: "close", reason: "Parent transport factory failed" });
        }
    }
}
//# sourceMappingURL=ParentTransportBridge.js.map