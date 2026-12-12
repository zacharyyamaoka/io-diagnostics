/**
 * The status of `capability` from the list in the iframe's handshake request, which is `undefined`
 * for iframes that predate capability reporting.
 */
export function capabilityStatus(iframeCapabilities, capability) {
    return iframeCapabilities?.includes(capability) === true ? "available" : "unavailable";
}
//# sourceMappingURL=capabilityStatus.js.map