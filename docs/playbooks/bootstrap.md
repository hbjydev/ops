# Bootstrapping a new cluster

This guide covers the process for bringing a new cluster into the repository.

Phoebe already has a checked-in Flux root at `kubernetes/flux/cluster`; do not
run `bootstrap:flux phoebe` to recreate an alternate root. The existing
Kubernetes bootstrap task uses Phoebe's active FluxInstance values. Any needed
bootstrap credentials must be provisioned before running it.

```
mise run bootstrap:op <name>
mise run bootstrap:age <name>
mise run bootstrap:pki <name>
mise run bootstrap:flux <name> <op-sat>
```
