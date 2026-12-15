"""Execution service: runs untrusted code and grades answers.

The only service that can reach the Docker socket. It owns no database and
keeps no state between requests beyond the warm container pool, so it scales
by adding replicas, and it can be placed on its own isolated hosts.
"""
