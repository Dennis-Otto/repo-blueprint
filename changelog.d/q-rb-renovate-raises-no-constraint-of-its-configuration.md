### Bug fixes

- Renovate no longer opens a pull request that raises a `constraints` value of the Renovate configuration, such as the PHP that the tools of a PHP project run on. Such a pull request could never pass, or let through updates that the tools cannot install; the value moves by hand, together with `config.platform.php`.
