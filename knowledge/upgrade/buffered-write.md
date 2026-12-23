since: 10

# BufferedStream.WriteByte
WriteByte no longer flushes the underlying stream when the buffer is full. Call Flush where another reader needs the data at once.
