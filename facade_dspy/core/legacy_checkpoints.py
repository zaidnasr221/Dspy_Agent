"""Frozen data for runs written before reading contracts (FROZEN: never edit).

Before reading contracts, a checkpoint recorded the sha256 of the source files it depended on. Those runs
are checked against the files as they were in the last commit before contracts (99083d7^), not against
today's files, which keep changing. A legacy checkpoint is migrated to its stage contract only when
- every source file it recorded is that last version (or reached it through CHECKPOINT_UPGRADES), and
- the stage contract today is still the one that code had (FIRST_CONTRACTS, at 99083d7): same stage
  version, prompt, schema, backend request version and knowledge files.
Otherwise the reading was made under rules that have changed since, and the run is refused.
"""

# sha256 of each source file at 99083d7^ (LF and CRLF checkouts).
LAST_SOURCE_HASHES = {'code:budget.py': ('348eda02501f94d99542c9020461867a815619aae1ef868389829527830ff29c',
                    '53ba22d4679d93e82bac2bac13efff57688506ab05e7507e25f784ed8df3e31e'),
 'code:claude_tool.py': ('c7c7aa46f8987aecbbd966686ea952e813287b61c14d782579a5ea9abbedb634',
                         'eac81783608e2bd8804da81a300094e98dd7cc352d14f0a5479e1d65c300fdf5'),
 'code:dspy_steps.py': ('10d58c6e6a866168040d70014fba5b249fde5cf8311de83f3c52ce89d5d76784',
                        'dc851f58038bed1b2258270eb6d7e2db0a8cc0b12dd4b1e3a93ab8da492f51b6'),
 'code:importer.py': ('0a7f448b70cbe30348c3386158f7d8d5239b7ad70dad045260cbfe0f066eb0ba',
                      'f01ed4389a0a0c117338ff8501e4c0af7232f44e2f3435ea795e53a453c170ef'),
 'code:knowledge/catalogue_conventions.json': ('237f1205e4d4508842c0d78cf881aa3cb04c00cdf73f119a4ef4b28eb8b36b81',
                                               'ccc0942b79a318c6ad42f8d38437bb0ae509dece021930765c8dd659bc7b111c'),
 'code:knowledge/classes.json': ('3a388e9035d98704b121b51bafc36831d8f0d248023118afb7b10de462e83f5c',
                                 '51c4906856270b20c8d0caa07de259e9e00ab48b4b6c516c2b8061ffc57d6e4d'),
 'code:knowledge/numbers.py': ('13377da5c5f52266895983164767109aeb88086329a7819d596bb19e705ec337',
                               '626408e769c144e80600eff48984f619dc5642a5c096252183f92b327c13980e'),
 'code:knowledge/spacing_notation.json': ('744536d44f93c1feef6f8d7125f5978a7884134c301ffaf8d7476938db7e1e95',
                                          'f7aa5726df261add9afea60008a553c877ffb798d385700bbef1bd7f8c09723a'),
 'code:knowledge/system_profiles.json': ('918eda3ad8e9360fccc26af6ba9edac70bce306eef0d9b8a2dab17daa5cac7a7',
                                         'f8fe7b07db763d18c23a6f47b86bad8c6c5e4e0d0dd38a3eaf7f22c903f06a85'),
 'code:model.py': ('419017e146bd4604913c338a626e4d45bea02d56ac94281e23d6dd843cbf0077',
                   'b5c1bfbc1577ca5bd6bba91866a4c4164900a6fdacb9074afceec76fa813959f'),
 'code:normalize.py': ('203a78b031d6c9173ac2f33a3651a5b58e27a208466ca10b06f637ad46e6c042',
                       '5871af8990eeef30a3b1d12122c5a57d1d0f0e611ceb8dce0746e957dbed259d'),
 'code:openai_api.py': ('3922f047feb37f2d7876429632269bd64c27c52c155115c5c5124966fec1fbd7',
                        'b54111aa7394271801c8a5e856e8fd8c48c535038254fcc1de55dd364ef7de08'),
 'code:opencode_tool.py': ('33636b5993ac53fde9ce511a09ffccc60d88b5baa54f2fef1382890e1ac6df0a',
                           'b2f3fc2c3597ae401be68ed7e059597b9ec05e5bbfe5198a2f5924a08f837f2c'),
 'code:program.py': ('c09893c4bf2f20f9bda73a033ff60d4839772f758717e2e91c766699d4f9a978',
                     'ebc4794f8d96c83c9a8b9d13b1213a9f00d0ef7e747bbb78d035706dab62433b'),
 'code:queue.py': ('56e1e25aa9bbed1b23b528069c3e3f8ae10b785100dcc8ec0b4bb9c6c25458c7',
                   '69ad721696136c1d3175c25a743d49bde111d82eac2b8490cbfd5edc434ab2ae'),
 'code:rules.py': ('56f5df473fc7223c1f19d18f42635092478bb14f054bac5fcb937322df05cc9b',
                   '7facaf5cb015135da0ae3af1e467efd4be7712c82feec8264ddae9e5b92418cb'),
 'code:schema.py': ('229870d0c6e0b9f92fd1aaaca8bd8c66f91d2824ef0db7c3b67ca552f2c4a715',
                    'ce73be5ed67c4e3a5f597448bb92699d907a24af2720546127d4c549c2d66f5d'),
 'code:source.py': ('c84304689442999396317f30af658baeac5b2f999c051da081065463cb658681',
                    'eaea90fb6d9906a11d15b4247b33f08a5d5981926d111fd3c4248c84ded1bc1e'),
 'code:tool_protocol.py': ('00a216201b3dcbeb1effb34b8993c61d096ab6826c028a8aa088a0c964fe2700',
                           '53a881e7afa8254ef1d638321d094c0c21d49501ae803d8f8af06084f44e3afb')}

# The stage contracts as 99083d7 wrote them (backend and model come from the run itself).
FIRST_CONTRACTS = {'document_identity': {'knowledge': {'catalogue_conventions.json': '237f1205e4d4508842c0d78cf881aa3cb04c00cdf73f119a4ef4b28eb8b36b81',
                                     'classes.json': '3a388e9035d98704b121b51bafc36831d8f0d248023118afb7b10de462e83f5c',
                                     'numbers.py': '13377da5c5f52266895983164767109aeb88086329a7819d596bb19e705ec337',
                                     'spacing_notation.json': '744536d44f93c1feef6f8d7125f5978a7884134c301ffaf8d7476938db7e1e95',
                                     'system_profiles.json': 'f8fe7b07db763d18c23a6f47b86bad8c6c5e4e0d0dd38a3eaf7f22c903f06a85'},
                       'prompt_sha256': 'a99fae69a940b079bb434fbb752aa171bc6c596ec43db7fded6e4045779b6429',
                       'schema_sha256': '2f29a6b5ccb25d199c8a04a4caa496798870fe7d565d1ff67a39e807114c9dd0',
                       'stage_version': 1},
 'region_extraction': {'knowledge': {'catalogue_conventions.json': '237f1205e4d4508842c0d78cf881aa3cb04c00cdf73f119a4ef4b28eb8b36b81',
                                     'classes.json': '3a388e9035d98704b121b51bafc36831d8f0d248023118afb7b10de462e83f5c',
                                     'numbers.py': '13377da5c5f52266895983164767109aeb88086329a7819d596bb19e705ec337',
                                     'spacing_notation.json': '744536d44f93c1feef6f8d7125f5978a7884134c301ffaf8d7476938db7e1e95',
                                     'system_profiles.json': 'f8fe7b07db763d18c23a6f47b86bad8c6c5e4e0d0dd38a3eaf7f22c903f06a85'},
                       'prompt_sha256': 'f7866730e84717ca5c2669639039c3deea63071285108dbc64393142aab4b15b',
                       'schema_sha256': '8b2a229dd9626f735a646b680ef95794bb8f7695ca2ce01148dfeaf557803e7b',
                       'stage_version': 1},
 'relationship_verification': {'knowledge': {'catalogue_conventions.json': '237f1205e4d4508842c0d78cf881aa3cb04c00cdf73f119a4ef4b28eb8b36b81',
                                             'classes.json': '3a388e9035d98704b121b51bafc36831d8f0d248023118afb7b10de462e83f5c',
                                             'numbers.py': '13377da5c5f52266895983164767109aeb88086329a7819d596bb19e705ec337',
                                             'spacing_notation.json': '744536d44f93c1feef6f8d7125f5978a7884134c301ffaf8d7476938db7e1e95',
                                             'system_profiles.json': 'f8fe7b07db763d18c23a6f47b86bad8c6c5e4e0d0dd38a3eaf7f22c903f06a85'},
                               'prompt_sha256': '28f9a3c26f0779554ef521f2f8f7361d82e6e3b827f1befc225780a1e7b4abbe',
                               'schema_sha256': '4e36498b163ca7616fa690b86476065793f1a120131a9363961b97f036669d58',
                               'stage_version': 1},
 'selected_source_verification': {'knowledge': {'catalogue_conventions.json': '237f1205e4d4508842c0d78cf881aa3cb04c00cdf73f119a4ef4b28eb8b36b81',
                                                'classes.json': '3a388e9035d98704b121b51bafc36831d8f0d248023118afb7b10de462e83f5c',
                                                'numbers.py': '13377da5c5f52266895983164767109aeb88086329a7819d596bb19e705ec337',
                                                'spacing_notation.json': '744536d44f93c1feef6f8d7125f5978a7884134c301ffaf8d7476938db7e1e95',
                                                'system_profiles.json': 'f8fe7b07db763d18c23a6f47b86bad8c6c5e4e0d0dd38a3eaf7f22c903f06a85'},
                                  'prompt_sha256': 'cdbe5ec6d08277e4fb43b36f9e508b1c8a9afe6371241ce9b5815dfd4ff61a0c',
                                  'schema_sha256': '70db7f9d64912da99bd9da6871365d4b19194abbf8df084c5cf8e0e2c9549ab0',
                                  'stage_version': 1}}
FIRST_BACKEND_REQUEST_VERSIONS = {'openai': 1, 'anthropic': 1, 'opencode': 1, 'claude-code': 1}
