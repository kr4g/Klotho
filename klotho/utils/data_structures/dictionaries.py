import copyreg as _copyreg
import difflib as _difflib


class SafeDict(dict):
    """
    A dictionary with a fixed set of keys that cannot be added to or removed from.

    The key set is fixed at construction. Values for existing keys can be
    updated, but no verb can add or remove a key:

    - ``d[k] = v``, ``d.update(...)``, ``d |= ...``, ``d.setdefault(k, ...)``
      and ``del d[k]`` with a key outside the set raise ``KeyError`` and
      change nothing. ``update`` and ``|=`` check every key before they
      write any.
    - ``del``, ``pop``, ``popitem`` and ``clear`` raise ``KeyError`` for a
      key inside the set.
    - Reading a missing key with ``d[k]`` raises ``KeyError``, as a ``dict``
      does; ``d.get(k)`` returns the default.
    - ``d | other`` returns a new ``SafeDict``, computed as
      ``c = d.copy(); c |= other``: an unknown key raises ``KeyError`` and
      ``d`` does not change. With a plain ``dict`` on the left,
      ``other | d`` is that ``dict``'s plain union, as for any ``dict``.

    Aliases resolve to their canonical keys in every verb of a
    ``SafeDict``, so ``d[k]``, ``d.get(k)`` and ``k in d`` always agree.
    ``d.copy()``, ``copy.copy``, ``copy.deepcopy`` and pickling all return
    a ``SafeDict`` with the same keys and aliases.

    Parameters
    ----------
    *args
        Positional arguments passed to ``dict``.
    aliases : dict, optional
        Mapping of alias keys to canonical keys. Each alias must
        resolve to a key present in the initial data.
    **kwargs
        Keyword arguments passed to ``dict``.

    Raises
    ------
    KeyError
        If any alias target is not a key in the initial data.

    Examples
    --------
    >>> d = SafeDict({'a': 1, 'b': 2}, aliases={'x': 'a'})
    >>> d['x']
    1
    >>> d['a'] = 10
    >>> d.get('x')
    10
    >>> d['c'] = 3
    Traceback (most recent call last):
        ...
    KeyError: "'c' is not one of this SafeDict's fixed keys ('a', 'b')"
    """

    def __init__(self, *args, aliases=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._allowed_keys = frozenset(super().keys())
        self._aliases = dict(aliases) if aliases else {}
        for alias, target in self._aliases.items():
            if target not in self._allowed_keys:
                raise KeyError(target)

    @classmethod
    def fromkeys(cls, iterable, value=None):
        """
        Build a ``SafeDict`` whose fixed key set is *iterable*.

        Parameters
        ----------
        iterable : iterable
            The keys.
        value : object, optional
            The value every key starts with (default ``None``).

        Returns
        -------
        SafeDict
        """
        return cls(dict.fromkeys(iterable, value))

    def _resolve_key(self, key):
        """
        Resolve an alias to its canonical key.

        Parameters
        ----------
        key : hashable
            The key or alias to resolve.

        Returns
        -------
        hashable
            The canonical key.
        """
        return self._aliases.get(key, key)

    def _refusal(self, key):
        """
        Build the ``KeyError`` for a verb that names *key* outside the key set.

        The message is one line: the key as written, this container's
        fixed keys, and the closest of them when one is close.
        """
        keys = list(super().keys())
        msg = (f"{key!r} is not one of this SafeDict's fixed keys "
               f"({', '.join(repr(k) for k in keys)})")
        if isinstance(key, str):
            close = _difflib.get_close_matches(
                key, [k for k in keys if isinstance(k, str)], n=1)
            if close:
                msg += f"; did you mean {close[0]!r}?"
        return KeyError(msg)

    def __getitem__(self, key):
        """
        Retrieve the value for *key*, resolving aliases.

        Parameters
        ----------
        key : hashable
            The key or alias to look up.

        Returns
        -------
        object
            The associated value.

        Raises
        ------
        KeyError
            If the resolved key is not in the dictionary.
        """
        return super().__getitem__(self._resolve_key(key))

    def get(self, key, default=None):
        """
        Return the value for *key* (resolving aliases), else *default*.

        Parameters
        ----------
        key : hashable
            The key or alias to look up.
        default : object, optional
            Returned when the resolved key is absent.

        Returns
        -------
        object
        """
        return super().get(self._resolve_key(key), default)

    def __contains__(self, key):
        """
        Report whether *key*, after alias resolution, is in the dictionary.
        """
        return super().__contains__(self._resolve_key(key))

    def __setitem__(self, key, value):
        """
        Set *value* for *key*, resolving aliases.

        Parameters
        ----------
        key : hashable
            The key or alias to set.
        value : object
            The value to assign.

        Raises
        ------
        KeyError
            If the resolved key is not in the fixed key set. Nothing changes.
        """
        resolved = self._resolve_key(key)
        if resolved not in self._allowed_keys:
            raise self._refusal(key)
        super().__setitem__(resolved, value)

    def __delitem__(self, key):
        """
        Prevent deletion of keys.

        Parameters
        ----------
        key : hashable
            The key to delete.

        Raises
        ------
        KeyError
            Always raised; keys cannot be removed from a ``SafeDict``, and a
            key outside the fixed set is not there to remove.
        """
        resolved = self._resolve_key(key)
        if resolved in self._allowed_keys:
            raise KeyError(key)
        raise self._refusal(key)

    def clear(self):
        """
        Prevent clearing all entries.

        Raises
        ------
        KeyError
            Always raised when the dictionary has allowed keys.
        """
        if self._allowed_keys:
            raise KeyError("SafeDict keys are fixed")

    def pop(self, key, default=None):
        """
        Prevent popping a key from the dictionary.

        Parameters
        ----------
        key : hashable
            The key to pop.
        default : object, optional
            Fallback value (returned for non-allowed keys).

        Returns
        -------
        object
            *default* if the key is not in the allowed set.

        Raises
        ------
        KeyError
            If the resolved key is in the allowed set.
        """
        resolved = self._resolve_key(key)
        if resolved in self._allowed_keys:
            raise KeyError(key)
        return default

    def popitem(self):
        """
        Prevent popping an arbitrary item.

        Raises
        ------
        KeyError
            Always raised; keys are fixed.
        """
        raise KeyError("SafeDict keys are fixed")

    def setdefault(self, key, default=None):
        """
        Return the value for *key*, resolving aliases.

        Every allowed key is always present, so *default* is never stored.

        Parameters
        ----------
        key : hashable
            The key or alias.
        default : object, optional
            Accepted for ``dict`` compatibility.

        Returns
        -------
        object
            The current value.

        Raises
        ------
        KeyError
            If the resolved key is not in the fixed key set. Nothing changes.
        """
        resolved = self._resolve_key(key)
        if resolved not in self._allowed_keys:
            raise self._refusal(key)
        return super().setdefault(resolved, default)

    def update(self, *args, **kwargs):
        """
        Update allowed keys with values from another mapping or keywords.

        Every key is resolved and checked before any value is written.

        Parameters
        ----------
        *args
            A mapping or iterable of key-value pairs.
        **kwargs
            Keyword arguments to merge.

        Raises
        ------
        KeyError
            If any resolved key is not in the fixed key set. Nothing changes.
        """
        resolved = {}
        for key, value in dict(*args, **kwargs).items():
            canonical = self._resolve_key(key)
            if canonical not in self._allowed_keys:
                raise self._refusal(key)
            resolved[canonical] = value
        super().update(resolved)

    def __ior__(self, other):
        """
        ``d |= other``: the same contract as :meth:`update`.

        ``dict.__ior__`` does not route through a subclass's ``update``,
        so without this override ``|=`` would insert forbidden keys.
        """
        self.update(other)
        return self

    def __or__(self, other):
        """
        ``d | other``: a new ``SafeDict``, computed as ``c = d.copy(); c |= other``.

        ``dict.__or__`` returns a plain ``dict`` that holds forbidden keys
        and unresolved aliases, so without this override ``d | other`` and
        ``d.copy() |= other`` would disagree. As for ``dict``, *other* must
        be a ``dict``.

        Raises
        ------
        KeyError
            If any resolved key of *other* is not in the fixed key set.
            ``d`` does not change.
        """
        if not isinstance(other, dict):
            return NotImplemented
        new = self.copy()
        new.update(other)
        return new

    def copy(self):
        """
        Return a shallow copy that is a ``SafeDict`` with the same keys and aliases.

        Returns
        -------
        SafeDict
        """
        new = type(self).__new__(type(self))
        super(SafeDict, new).update(self)
        # The key set is a frozenset, so the copy may share it; the alias
        # table and a subclass's attributes are copied one level deep.
        new.__dict__.update(vars(self))
        new._aliases = dict(self._aliases)
        return new

    _OWN_ATTRS = ('_allowed_keys', '_aliases')

    def __getstate__(self):
        # 'attrs' carries a subclass's own instance attributes.
        attrs = {k: v for k, v in vars(self).items() if k not in self._OWN_ATTRS}
        return {'data': dict(self), 'aliases': dict(self._aliases), 'attrs': attrs}

    def __setstate__(self, state):
        if 'data' in state:
            super().update(state['data'])
            aliases = state['aliases']
            attrs = state.get('attrs', {})
        else:
            # A pickle written at protocol 0 or 1 by the code before
            # __reduce__ existed: copyreg._reconstructor has already put the
            # items in, and the state is that code's instance __dict__
            # ({'_allowed_keys', '_aliases'}, plus a subclass's attributes).
            aliases = state.get('_aliases', {})
            attrs = {k: v for k, v in state.items() if k not in self._OWN_ATTRS}
        self.__dict__.update(attrs)
        self._allowed_keys = frozenset(super().keys())
        self._aliases = dict(aliases)

    def __reduce__(self):
        # The items travel in the state, not as pickle's dict items: pickle
        # applies dict items through __setitem__ BEFORE the state, when the
        # key set and aliases do not exist yet. Building through __newobj__
        # also memoizes the object before its state, so a value that refers
        # back to the dictionary round-trips.
        return (_copyreg.__newobj__, (type(self),), self.__getstate__())
