since: 6

# WebRequest, HttpWebRequest and WebClient (SYSLIB0014)
Replace them with one shared HttpClient. HttpClient does not throw for 4xx and 5xx responses unless EnsureSuccessStatusCode is called, while WebRequest threw WebException. Its default timeout is 100 seconds. There is a synchronous Send method for code that cannot become async.
