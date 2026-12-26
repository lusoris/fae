# 106 — Census and identity refinement

Refines 04, 13, 20, 23, 26, 29, 38, 88, 91 and 94. No new canonical owner. M01 contracts, M02 observations, M03/M04 assets and world model, M09 validation, M10 authority, M14 native adapter, M17 projections retain existing boundaries; check actual canonical module register before implementation. This is a draft evidence envelope, not a frozen wire schema.

```
AcquisitionScope {scope_id, platform, build, map, save_generation, role,
                  provider_set, load_order_evidence, config_digest, completeness}
PackageObservation {provisional_label, source_kind, native_id_optional,
                    declared_version, active_state, digest_kind, digest,
                    inspect_status, reason_optional, evidence_ref}
RegistryEntry {scope_id, registry_kind, qualified_name, origin_evidence,
               semantic_revision, native_index_optional, registry_epoch}
AssetDefinition {definition_id, source_identity, xml_reference, native_type,
                 effective_specializations, config_constraints, evidence_refs}
AssetInstance {instance_id, definition_id, resolved_configuration,
               native_handle, lifetime_generation, owner_scope, attachment_graph}
ApplicabilityRow {definition_or_instance, configuration_scope, operation_id,
                  provider, authority_context, applicability, support_status,
                  evidence_refs, missing_prerequisites, invalidation_scope}
```

Never use localized names, bare filenames, native indices or object handles as globally unique identities. Native IDs may be reused; index/name resolution bound to registry epoch and definition provenance. Qualified origin can remain unresolved; collisions require quarantine/manual reconciliation. Distinguish same name from replacement with same identity but new revision. Resolve observed effective definition after load, not merely declared one. Digest kinds (descriptor, complete artifact, resolved configuration, effective dependency context) are non-interchangeable. Unknown active status and unavailable content stay visible. Do not deduplicate across package labels solely by descriptor hash.

### Coverage accounting

For a declared universe of assessed asset/configuration/operation/authority tuples, partition into verified, tested failed, applicable untested, applicable unsupported, not applicable, unknown applicability. Expose all six counts and the enumeration scope, plus registry categories not enumerated. Known applicable = first four. Tested = verified + tested failed. Verified fraction of known applicable and test pass fraction are distinct; neither is complete global coverage when unknowns exist. Unknown/unsupported operations cannot execute; manual native path stays unaffected. Zero known applicable or tested denominators are undefined. Multi-provider evidence must not double-count a capability tuple; provider-specific qualification stays in separate child rows. Sampling strata cannot be labeled exhaustive. Conditional or changing configurations require context-specific applicability; do not expand all theoretical combinations and declare unsupported if invalid combinations were never available. Use pairwise/high-risk tests from 94 after enumeration, not as evidence of inventory completeness.

### Lifecycle and acquisition

Read-only snapshots after type registration/finalization and relevant instance load; detect version/context/epoch changes. Incremental batches bounded by elapsed time, number of items and serialized bytes; interrupted snapshot is partial and its completeness marker cannot be set. Store local fingerprints and observed differences; do not scan proprietary packages beyond legitimate access. Runtime capture must not call mutators, reload store, spawn vehicles, purchase or change the save. On session change re-resolve all ephemeral identifiers, requalify affected rows and never promote old evidence by matching a version string alone. Record actual phase, provider order and server authority; static scanner emits none of those. Bridge budgets and mod writer conflicts routed G02/G03, security to G34, dependency reuse to G38. Static prototype is a research helper; evaluate Cistula file handling only at pinned qualified dependency, not mandatory. No new generic scanner library beyond this prototype.
