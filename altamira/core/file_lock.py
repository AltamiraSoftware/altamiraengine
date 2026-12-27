"""Exclusive inter-process file locks for Linux, macOS and Windows (stdlib only)."""
import os,time

if os.name=='nt':
    import msvcrt

    def acquire(handle,*,blocking=True):
        """Lock byte 0. Raises BlockingIOError when non-blocking and already held."""
        while True:
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
                return
            except OSError:
                # LK_LOCK gives up after ten seconds; flock waits indefinitely.
                if not blocking:raise BlockingIOError('Archivo bloqueado por otro proceso.') from None
                time.sleep(.05)

    def release(handle):
        handle.seek(0)
        msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1)
else:
    import fcntl

    def acquire(handle,*,blocking=True):
        fcntl.flock(handle,fcntl.LOCK_EX if blocking else fcntl.LOCK_EX|fcntl.LOCK_NB)

    def release(handle):
        fcntl.flock(handle,fcntl.LOCK_UN)
