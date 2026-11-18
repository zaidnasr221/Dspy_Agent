"""Known source revisions whose committed evidence can be reused unchanged (FROZEN).

Checkpoints written since reading contracts (core/reading_contract.py) depend on the stage contract, not
on source-file bytes, so this table gets no new entries. It only lets runs written before that migrate:
on their first resume, a checkpoint whose recorded source files are the last version before contracts
(core/legacy_checkpoints.py), directly or through this table, is moved to its stage contract when that
contract has not changed since (queue.legacy_matches).
Earlier and accepted-current hashes retain their original compatibility direction.
The literal includes every historical entry, including mixed-line-ending variants.
"""

from hashlib import sha256
from facade_dspy.core.code_refs import code_path


CHECKPOINT_UPGRADES = {
    'code:budget.py': (
        (
            '75e60f96331d23bef4749b12aa1c46a9cce52dacd3382abf3003ad35cdb0b6cb',
            'be6e53d460db4ad3f5031e3cc3077e582e73d1723758a4d2424b6fd63975411a',
            '4d85fca6c0eaf821612378be0e5d30e2ef11ebaa0829c6418c30163e43e39ec7',
            'dbc02c2a26f46738f8ce8992d3e48b30e9d8798a7c6485c5b00a111989d92501',
            'ac73e52fe1cd9818957f2c5e6c734dbba508a4d15a49213b6c926a708fddbb33',
        ),
        (
            'be6e53d460db4ad3f5031e3cc3077e582e73d1723758a4d2424b6fd63975411a',
            '4d85fca6c0eaf821612378be0e5d30e2ef11ebaa0829c6418c30163e43e39ec7',
            '53ba22d4679d93e82bac2bac13efff57688506ab05e7507e25f784ed8df3e31e',
            '348eda02501f94d99542c9020461867a815619aae1ef868389829527830ff29c',
        ),
    ),
    'code:claude_tool.py': (
        (
            '1354f0fc23912a919ad52c700c6e70780e7ca5d319a7f7fedd6face7ede231fd',
            '83fde2c00e020f74db79eed244d36e1e421dea034fb0047ed2d22da40a2b973c',
            'c4062837d1c81004ed26bb12695822702922da9fc1141ef3bdfd14311def1938',
            '68bc293df2e3c345b72f2eb8758c8d9f1b5cd51ceb5f8fc799157e411c420696',
            '10b802a2c4ebc0d29325ae20443c0c7d719e954fd0d1681e3f5ef9235f7c08bc',
            'f30503dcf62ac145fcc3477fc6d5250f9423b4656fbcd49e034e6d01e036871c',
        ),
        (
            'c4062837d1c81004ed26bb12695822702922da9fc1141ef3bdfd14311def1938',
            '68bc293df2e3c345b72f2eb8758c8d9f1b5cd51ceb5f8fc799157e411c420696',
            '10b802a2c4ebc0d29325ae20443c0c7d719e954fd0d1681e3f5ef9235f7c08bc',
            'f30503dcf62ac145fcc3477fc6d5250f9423b4656fbcd49e034e6d01e036871c',
            '072f1aed45d4c481065d669d467441630b4b3edbd247a84feec8d7a3ddeb5c65',
            '8bdbd43139fa6b78a5a86719241808186fc42a62654daee58ebd770b531b89d1',
            'bc1f68ecc0865e8c28f45ebc4cbf61e2910a4f4ea82318f7e06ea00a48b2b325',
            'b5a5fd6e46f27a7b48592354759d1af309b49be1938e0060480e6fe1c9683535',
        ),
    ),
    'code:importer.py': (
        (
            '06ef809e82c50a5b04dcc621e5c50bbcf5ae4fda786f9ed95a643d97840ffe12',
            '59065c1dd533405b3cd693c9f6ab625234ad89ff8d6d4eb4c2521bdac13a9b14',
            '747b3e96171d07cf8cd70130cc94f3aba5056e02f59ba506aba3e8a53aa220fd',
            'df410d0ec46e9a8119f1870a323661d7b797bae788c4518aebcd8ee2f3e98688',
            '8551709e6688b6b62acf2b9e412b555c9de8fc6ff2d9161a372e3e23045b5093',
            'd62d2f7e6f8650e3fc743333a56486ea70b9e14080fb972d335d8adec40cf148',
            '1e94d517c10eafea20e4ae70bf2b885be20028c951baec65ce485b34fba6a7fb',
            '65fd474a3dc2add1eb5f902a9e7f8f5753ef394064a6a8b9acc8de6dfa47cede',
        ),
        (
            '8551709e6688b6b62acf2b9e412b555c9de8fc6ff2d9161a372e3e23045b5093',
            'd62d2f7e6f8650e3fc743333a56486ea70b9e14080fb972d335d8adec40cf148',
            '1e94d517c10eafea20e4ae70bf2b885be20028c951baec65ce485b34fba6a7fb',
            '65fd474a3dc2add1eb5f902a9e7f8f5753ef394064a6a8b9acc8de6dfa47cede',
            'eadd3f0b47a3881f520722466fc39602eb4fe63bcd63ed2b9a2b191456d9060f',
            '51b74224aaee5f5d8b4c0b055d672468f061d1caddb8e95759e0d35e70db6654',
            'f01ed4389a0a0c117338ff8501e4c0af7232f44e2f3435ea795e53a453c170ef',
            '0a7f448b70cbe30348c3386158f7d8d5239b7ad70dad045260cbfe0f066eb0ba',
        ),
    ),
    'code:model.py': (
        (
            '8f6c4cd12f571674b0cf80bd3f204fedd887745c60cfc097cb70a3328a3c5a36',
            '3ca65f73aec53aa7612fc5c095305f76654c3964e766ec863d28700b56aa837d',
            'a0809c148e9b67f80c27e98529400ec10628de74d36ac573b624a8510a607b2d',
            'c96d3380eedb0278f667320ad42e809ab1649b93346e6aec0685d4953069d3e4',
        ),
        (
            '8f6c4cd12f571674b0cf80bd3f204fedd887745c60cfc097cb70a3328a3c5a36',
            '3ca65f73aec53aa7612fc5c095305f76654c3964e766ec863d28700b56aa837d',
            '7b9efde2f27c5b100c8ea3d6b30045c862c93d2237191d22fb10266afb387fa4',
            '08e67950020174441b3731bc0ebaa70812ea82502f93302dbc0ba2c4db296d4d',
        ),
    ),
    'code:normalize.py': (
        (
            '4e58a9ee766568c44d7919377441d1f2dac7a09654b0cd1b9d1deb37900ffad8',
            'ef83d7d25ef58331747cc1933768d763be6170d22b81da5fda436f0bc405915f',
            '1d7e51a97622fdc529e346f50e361df9baba98b061aced4fe815e9a4d2e1a271',
            'b9bc04b53078123ca05923ddf4a02d6db91a6f7acf57780aa54d8a2ad40da501',
            '0b08ab65cd13854199a4b417b71325153908b052ab0516128adead1304c3ad73',
            '80a0235ac4ac5f3c28d8bc75020be434989d4560d12564738ea8d954dab8d58a',
            'c0fc401bedc4185b3dc8fbff8f94dace6151718718826cdd047c3a6b700d9698',
            'd01fa79327dc56dd9854842a5d83c31917839f4bbbde2cae63149fed0bac0500',
        ),
        (
            'c0fc401bedc4185b3dc8fbff8f94dace6151718718826cdd047c3a6b700d9698',
            'd01fa79327dc56dd9854842a5d83c31917839f4bbbde2cae63149fed0bac0500',
            '28830991eae0e027893e8ddab485638e291e9fdc8cea878c0a91380b74978cee',
            'a69e3eaac7cd8024db074fb3de3335e04c2d7c992183055404fbbf3faf5ecc12',
            '5871af8990eeef30a3b1d12122c5a57d1d0f0e611ceb8dce0746e957dbed259d',
            '203a78b031d6c9173ac2f33a3651a5b58e27a208466ca10b06f637ad46e6c042',
        ),
    ),
    'code:opencode_tool.py': (
        (
            '63ffc743827a8229d5f4de872b22e7c91942b5638a1f4dc61c96f96a1e1ef6d6',
            '71543d273243775bc0790c69414d5c8d46d87bbf64f41770643699b57f945c3f',
            'bc8e1c440b717ad99df7864523852733571a29f98fd566669f6548546ae7793d',
            'cb7e93c1ddd70cbfb086a0a5d6a12093c9824a84f0c4a72bfd673cb1e1dfb2b8',
            '30e2c6a6a45f51b2e783816611b75dba1f84e9cf2651e3c66461dcb05ff3dbc3',
            'f04b4a9fcf09cbda47fd59f53f40fc0f05794d1b1fae166f074b51cdb792cb05',
            '6b31e2ebe3498133e6048fe98d12cfc4984e0eb73f8e7b3cc7ea4aaa711cca65',
        ),
        (
            'cb7e93c1ddd70cbfb086a0a5d6a12093c9824a84f0c4a72bfd673cb1e1dfb2b8',
            '30e2c6a6a45f51b2e783816611b75dba1f84e9cf2651e3c66461dcb05ff3dbc3',
            'f04b4a9fcf09cbda47fd59f53f40fc0f05794d1b1fae166f074b51cdb792cb05',
            '6b31e2ebe3498133e6048fe98d12cfc4984e0eb73f8e7b3cc7ea4aaa711cca65',
            '0050f870e1ba5affb3a9b68171e1bfb1ca4b1644fc223e716427f35aeac15248',
            'a836704153a12fe4f0d81ba2b76ec49ef24445f7e467e86745631b2120b3d4b0',
            '0b4b986ae8ecd7a78bff9b396efe50b74bbf86b5623d9913dd58574a10072f9c',
            '2c1a60195a5f2baaedcdca9b1f251cd9fd8ddffb36b162f4f88093e733c605e9',
        ),
    ),
    'code:program.py': (
        (
            '0da63f7e032846432a423d9987096e9233769d55baca372103c36f5eea97abac',
            '356e1bf6e07e5cde017aca01b3a7cafbc1070ed520af21afb9838d0b79f8608b',
            '39e54a65f7247842cf864c85c500cd4b31f75b200c5f3c0c8e9b56ea08270d4d',
            '4dfd4e4376006d1862fdfa9e4f149dedfd662c7e967437e1eb6229690ce9a069',
            '5036e61d0293a5f78eef53c515f71d0566ec5419dc49ac41204cb3f6594f689f',
            '51b7ec8d17c012ed211aab3022167b42014a318685aef51eafaaf3a63de94d23',
            '540e6e6d8ef4e24542ae7406e576e825f3cb1339ac82bb317eb867ebc3064144',
            '5fe917d145f1865ebc327bc4b026b2f8991f875031489585fd841c5d5f274677',
            '6f4f1cd2fc44c7983aee885322d2424652de9a3477a3624aec6107f72383ff7c',
            '7214615d09148ac9014c386f2abcbd1ef3b8fa5996b69d89db4083e58e4fad65',
            '7b77fd184d3ea86d20d91f9e414bbc9b329be4ac6984ea9e6757fc16f202d16c',
            '7c773cd95ff7fdda78e03e497dfb0ae27833ab32a5982f779eefdb7e705453b5',
            '7c7ae4d66d43eaada399ab1469eb8fa58961a75f9ce1c0287edab6d3b4f19cdb',
            '7d5322bc9e7a035a747ad748891780400ecbd3fcd7231c2ba367850253691788',
            '98d373b6c3e04d43519de83e03ad3e955fd1a0057be2ca43c2dcfbf24fabf3fc',
            'abe42dfcf9d96922e5d3ffe2f18748cef7f5f247705711a003b7f5ca8ba8d7ff',
            'b6a4d87b9a4966617cb3783f1584f808323a28bf7f7e3cbc01b8f6cdfaeab978',
            'c9b8212cec455a35f251f6f6024d6fe2430b200061999a264225ecc229f909ec',
            'df54d0ab856f7dff5ffdce3005f455c81c5e25af4b96d7478214e820bb74c754',
            'e33fa6fcd99cf282eefb1b256fe7bc0bbad443c4d2ecf8f0201cbb80dbae34c9',
            'fd36bb2e3cb4230e41f1aabf928225829bca1e6f8b0f80133b61ce91ff803459',
            '46deb204b875871b43da4e88f0d4f51ac14365f61d5b1daba9cde4e060521445',
            'f9da5a3315055c0d23ffd86925d88eb09950d5b4319c5b14bd141e2751b4a1a0',
            '531e702feff08cb76825eb738856311b4e5e759214e13be727a21da489d36c0c',
            'a53eafcaa95ee29be0d322e82df5d1cac37057d89d44a07a523b3bdbdff973d8',
            '14dc3efcf0d43aa5e36b85c793ac3c9cfb1f38c5e95341fde56b6ec11b5aa548',
            'f991030c874ffe5bac7c4e587503b23263f5b9079d548edd6efecfc76fc0ae4a',
            '8373493c5eb849d84bb4710df1f34ae8603a87ad5b65e9ec49245ada0b12a8b1',
            'befc279a15136cdba66edc1a68f47ef09e8050242938046dc01eaa102b96a3eb',
            '2b87d88f84cf4a4dd3beee592f9df7403092978d6d903d1982cbcb948eb81edc',
            'a357b55714ae755b430164677e05b11cef8baa58b79e27ac5a9ae6b167ffc4cd',
            '3b48783354723b1ff9cd05afe558f64f9c5662fb030f052d622a5f8fa4b6b1a5',
            '852a4e7e5033d362c291464e1742a15db741a346320fcf909a0d864770930b6e',
            '8c7df21ad35d1f61edf2dca678767cca8b76e645bce62cbd5c7b23625c72897e',
            'd0217f19c0a9ca5a218e91cc96996af3ab375b2cbf2b987add9aea4d1e799f3b',
            '3be7d9738e429cb192bd38446408da4c0ef080ac13dadee1bda7ff76cc77a8da',
            'bfa1765fe4b243fce14d75b8fc59c940630b1c5b20692c7032b5752af0885b34',
            '919696c21e33e5d4e293d930bf708678b10c3c024dcb7a2fd2e96f5be2bbf712',
            '3944322a5d909b02f551db01890495f6fd9e33d38a5b49c8233f27433a405e95',
            'ed5b7de38c55124a63c83b84ed35e1f07ce019a1fa567abcecec76bdeaf77993',
            'b8b2fef784779f78fa4a7a3439f51adccb78869271700c7afd20ba84db873663',
        ),
        (
            '3be7d9738e429cb192bd38446408da4c0ef080ac13dadee1bda7ff76cc77a8da',
            'bfa1765fe4b243fce14d75b8fc59c940630b1c5b20692c7032b5752af0885b34',
            '919696c21e33e5d4e293d930bf708678b10c3c024dcb7a2fd2e96f5be2bbf712',
            '3944322a5d909b02f551db01890495f6fd9e33d38a5b49c8233f27433a405e95',
            'ed5b7de38c55124a63c83b84ed35e1f07ce019a1fa567abcecec76bdeaf77993',
            'b8b2fef784779f78fa4a7a3439f51adccb78869271700c7afd20ba84db873663',
            '8914e491418da1534f7f6570145b098b670aee2138b41dd29e1749850d107102',
            '8107f37b208f9544813ecaa78bc78e9e8425f70a5f2978a240f25cc84c5a50f9',
            'da9b59b73a944545a86b1f476ac731c5f146c2353e10a5786627f8bd4dae3542',
            '24501ba5bc30ca4be16fedb5fd785ad5535f5f9b9a7d3d7ed28f4ecc3a8fa884',
            '150e0723f7a09cbab80b598b2fcef5e88a9021f59e3623b8f41e4a6689248210',
            '1bd26b5da00d8068be0a5d61d25cd685bac7cb428add41b70b8044270752719d',
        ),
    ),
    'code:queue.py': (
        (
            '1310386dd79c65e80a6f1a389ba30ee2eddc8bfc4b4a2f8d3f9f9e6753ba36f0',
            '48be6c5655b529424164e50d7ad18038343e6917e750a5923cfd55fa0c3c20a5',
            '7aeab499bd345eda8223e645af4895c00207b4cbf8b5c4a5f3db403e947c4ca8',
            '99f8eeee2c4dad42c0675e814d749fcdd6c18921fddd0bd59d8f0e749620f7bb',
            'c881db8bb0e8af9d20b04840a4578aa46f9fa0b0e8640320aefa3c4afb637cbb',
            'fc0c438384b67fa6d88f1dfdfe3462ecd80680f4e000bcb5a03d6c55dfcc509d',
            'd27545172168d1c6b9abbb95422255e2f7c89a67cb1c4a2d628dc718110e4098',
            'fcd8b05b64e35cc12ca52538e7d16d7e989b57d3cdd05206214c9112fb6db023',
            'a9c508ca9c2b2d25892594dbb037c7f96b9674018b76e0fe76b027fe58d7d458',
            'e4e29c755055d01c80325484fabfb83f8faf5e4cbb6c48e7ad27c457a3fd29a7',
            '78061a3ff9c6490a341d58b28e3dce69dd30b76b9e3fc4d03f9bfd4d6d2b56d7',
            'b6924d8585481dfde0a5bd95fde817da25f10eee7e576f2905116b90cc45ad4f',
            'e8771b8c0c4183fc119a24103a13c5ee9b7cf7bdac55a06defce8129caa67d23',
            '489c4e2d494bb557835c229ae5e4e8314a86de8055ffa3cc3c60543e5cacefa1',
        ),
        (
            '78061a3ff9c6490a341d58b28e3dce69dd30b76b9e3fc4d03f9bfd4d6d2b56d7',
            'b6924d8585481dfde0a5bd95fde817da25f10eee7e576f2905116b90cc45ad4f',
            'e8771b8c0c4183fc119a24103a13c5ee9b7cf7bdac55a06defce8129caa67d23',
            '489c4e2d494bb557835c229ae5e4e8314a86de8055ffa3cc3c60543e5cacefa1',
            '126834be2aff2a99c3f20cef04922bb42fb73b70a3f2806bad40f6bf7e602bad',
            '6724372fe5259e611378aae206fda3d92f43209283ade5b69e3d05f4acf1adcd',
            '3cb32411203e4b7402f79648ab1f3d697e7e33de5707a96046b0a149c6f16e0d',
            '5c0189f14a576f606ebf5909f79cbbdae2b393080597b146951ebe5b52862cef',
        ),
    ),
    'code:rules.py': (
        (
            '08885f2b1563d6d09de29beef0324dc749880a422dca10a04ed3b706b113aac9',
            '3d923b6eb9b9e021cc1d97fd498b1a83d4fb74d157966f24c059d87de1601a91',
            'e993ee048d8de76fd0c596805e84cf94d2741e5288799cbf7a0ca85ddd588ce3',
            'bc9857ef9d3a7b2bc6b979909924c1e7aa94f7794cec591e305952e23cc400b2',
            '82f2250dfd1d86df1c2ac048154d34c61242fa11ce03792afad1661d87c236c6',
            'fa8a11bddd02fe187b6bab871c9caa75aadd3cd7856fd1ccd86e38097b3b2015',
            '18ecd834afd3331beeee6aaca91d468c6aab88283bc7cad1a863ab10e57708b1',
            '19d0a9b2e8f9714d88bfb2aecb1c856729c388e176d3e1441fe0af3676fe9db1',
            'fbe6124a12814b91c50d63b7722f4ee800fe55885eb9d06b744787637787d96f',
            '1a71353dd571517675d8d11456e1ee05c322b30edfa2544135e4768db3cb539a',
            '970b5d835e1f411d3ca4e0a0b575d3bf29647b50e9fef976baa21940775043e2',
            '3d031857ba1df765501c66d07f21f286d525e595f9ae64e96a6bacd517da42b3',
            '9bdcd79cfb2ef7eafd94ab9f9f9d6123dad7f6d81170afcea15f30ecf476432a',
            'fdd60163e8222c47f2da9803a3d2760f4d3a2010a74f514eaae7b92728d6cc1e',
            '91dd59bea2d7ec1504db2b2b800d244ebc3ccc81b788a372746c659da6dcadb6',
            'c87f45cdf7f9587686a6c778d9c930c551c05a569b8b2544b1847a6da4673d87',
            'ba6f7186b06f500744f2c8c2d89119ce1cd405d3ee0a1e1c78bb4e839113136b',
            'be9623dfa98f957076212d55f45aee0deb1df4d5abf1f775ed6ab94862b6ff6f',
            'b8380242793f3c2e7f5765c06fa27ca27f760e0279b2298c906ff23928291cde',
            '8ae950ae45f87350997d786f46390d15bc07d2069448587bb7561c2d3586f42d',
            '9d854568b08834b45621ea1a68ab18f5ca03b01c795b0d7403a30cdd1ff35295',
            '27b00ee147274f7f73519a4de06d7210a913052efdadb19535c0398540e28f9b',
        ),
        (
            'ba6f7186b06f500744f2c8c2d89119ce1cd405d3ee0a1e1c78bb4e839113136b',
            'be9623dfa98f957076212d55f45aee0deb1df4d5abf1f775ed6ab94862b6ff6f',
            'b8380242793f3c2e7f5765c06fa27ca27f760e0279b2298c906ff23928291cde',
            '8ae950ae45f87350997d786f46390d15bc07d2069448587bb7561c2d3586f42d',
            '9d854568b08834b45621ea1a68ab18f5ca03b01c795b0d7403a30cdd1ff35295',
            '27b00ee147274f7f73519a4de06d7210a913052efdadb19535c0398540e28f9b',
            '71d64b013ad2e8ffda9252ecfb6a24a3495bc31a8855be34e3b889ab3e5688d4',
            '1c41c0b27867b3ccea25e1c1c4104b379621019be09e98125f453de9b18d28bf',
            '79544b3bd1b6e70dcccdcfd7c3c206b4928dbb891b32aa752cbf1b055cdfab2b',
            '66bcd3cb1487c2599beccf194f7512edd4132799e597eb4670f8e319e6d0ba21',
            '2c24617254c0eff15798a9e3dc785081ca75904952af10a2389c3e600d36a164',
            'fafdc8578edfac3f87605c34c598856624b7964ab7622b7eef9a04d064e24b27',
        ),
    ),
    'code:schema.py': (
        (
            '3c041b71f3ea7ec765bacd982e94c8960c61784f357635e0e22db0c74ebc509d',
            '3dc8cd2df6798767d14222c8d7bac8f97da5d77b1a65ecc5b091d68734df9b37',
            '7274da35f2bddac61c7389d0c88e29af6d610ddb25da17f87879405fce91a87d',
            '9367b24e321ef5f4fe24a7ceaf9e7a68220567fa41075cc390227dae4744907f',
            'c5c64f2e2f7e701de716c74eca09e5223735a9a94009413a7670f0b8f89bca67',
            'e4b5431703e606b927a283d22cae7a36271936fad38cc6fdaab7cef0470a8138',
            'f0a04e3d3bd1b4b958a23bcc131b0a3fdbd8fbac7257bde6b273f3cc0518b507',
            '4e2fb5eabc52d8476de8912e8974dfe98be8f983cee0018b1ec31f2486102877',
            'fd5d60d78e15f42dc7e362983dee6fd164ee5520b01d7cd3343b939ef1d23268',
            '29e152f1e0a9b1db03242126369e93ac627fdc5d001d2a5ec220f8a525f65fb2',
            '537d9c2411d3b4137bca554390464afc46dc3e29fec66f56d050deaaad24769d',
            '333c4e81fdb41682fe2b1ba3328dc4836b36da6a861c7c0ded3681a3f06628c3',
            'db823d28756b9d83cf5481b7435794fb76a1771a44a81513a73f1ef2e7aeb56a',
            '8e2ca0a0c4c162cd97ecc055228629cdc296c394f69d9e1603446f4178251a11',
            'e274eef478b2d9590e93231a98897558345a0174c676b7bbdb2f1014fb821a7e',
            '50e6791ac2876c7b9b927b7c7510b07bad461ce5c12f8e81416e6b47f94676bf',
            '95d566e88bae5e9a76d86dabf82902f9926d048370f8b871c47467331b04c44e',
            '2af9c150dd4d4e19f690a20e2cefa26b0ddfdff8789b4b0f9fafec23b9361214',
            '732850af9a3d88109c36b0cdf5739b955f76faa9cd08902b5973767ad3159e9d',
            '4d3002914c6aaf78c574c5a3ede61f6d273af2daee14fe4ec27ad4c33086a58e',
            '5a4917d6f0d5fa84bcd3450031f605014458ba61135ac07758e8d51c61c1f611',
            '3736f78375e5b340a6211baf10d750a7f7341ab2fe5f12219bcbd2d610cefda6',
            '469c4642bce36d924027c4bfc8cc53f4917a5bce01bc11eabdf8b5ab599b4453',
            'c42c8e1696294f4ea2dffcc81516c0193a20778206932b8e7ede85518994a2b1',
            'cd945bb4ef67ff603862a7946f36778ccf38132853e69de250ab37e477f1ef5a',
            'a771b885e529f73a0d3b006e422dd08fc7c0a773b8cf1b4a5238335b53c54f74',
            'b957b84e4b887cec65d0264b3a36ac3b6b40fe88a91da93facb66c47652bbd93',
            '0dc90e72120bbe3caf3dab59aa482408fa9d941e5defc360cca94ceb2c9bc16b',
            '4498c6225dc4f68905d216f84bfe3dfd018f7228883efecb92b78526b5c8e34e',
        ),
        (
            '0dc90e72120bbe3caf3dab59aa482408fa9d941e5defc360cca94ceb2c9bc16b',
            '4498c6225dc4f68905d216f84bfe3dfd018f7228883efecb92b78526b5c8e34e',
            'a235680044479fd9c114fa5546b943d7930923ef5ca9433c0159bc040cec3cb0',
            '15b38f4e8bc1e1301f6dbdacad65bdd5166dfd80c7b25fd4da0af8752395017b',
            '4d546a12c12b0d9a8617bed45dd694b64d6c3f871fca0f8bfbd016bcea42ca10',
            '3d076e79d2936dc5e5f992c0b4db9897011ff3c8c37567565a52c8565b828993',
            'ede8c74f13a9c5a340bc89ae3d291531a437188746ea5f057be5b05ac492e54f',
            '73fc46050fa9a2aa1e5e8b56a8e8d33c574a52dff0dd9aea83e4f0da3a94bda2',
        ),
    ),
    'code:source.py': (
        (
            '06b17abe684286458fcfb8ba9da42c6507419b552eb61124a9e4a1a7a8ea4c5e',
            '21cf4f96b937f2ae9efb1b0e1ce2b2ae96308c68f880bfb1482cb85486cf3bb6',
            '44375513d893b05526daa4e171f698116ac482cf6413bb676e4345232f9f528c',
            'a03dc0ca6b77ab4d443c80f2c2d56f52f8810233adbebc205c0fb62e9a1bb348',
            'c64d747d02f6c62a515d4acdb205e5dfc9de27ff6726c565b11c9a1753e1ef6a',
            'ef739682787ab9937d46daa06225a09382c07c8ed359201f021e0f0c243375fc',
            'e7f3a68996bf64804e0296243cbf972f91ca6911c6a9964996b716d292c4b1ad',
            '68b50197f94b8a80af865054d6f1cce69d046d702817e1e7a85517bb6d9d7d75',
            'f7d6e541f4cd9d086b6fcd5682c3a27fca44368cd20f8c420706a06222edc9f1',
            '5b64ce289205307693f57b86dc28f77c729813fa112d31d7c5dee2d954b295eb',
            '05a879b1ae1af702b59370ebb9d2f2e4a8817da0c93c2d9dd5568bf72f1609a9',
            '220d5d56d34a0368729904e07ee34db70c3e53903eacab2f5368b1acc78c5cde',
        ),
        (
            'e7f3a68996bf64804e0296243cbf972f91ca6911c6a9964996b716d292c4b1ad',
            '68b50197f94b8a80af865054d6f1cce69d046d702817e1e7a85517bb6d9d7d75',
            '05a879b1ae1af702b59370ebb9d2f2e4a8817da0c93c2d9dd5568bf72f1609a9',
            '220d5d56d34a0368729904e07ee34db70c3e53903eacab2f5368b1acc78c5cde',
            '14ccb7a26be42f26c8671cb0bb4fdd02cd40aaffa4dc77081a29ea5c09ce6344',
            'a9288af3c66715c1b27118336c643e7a1760adee4124f05df6b0da3ae6e44ddd',
        ),
    ),
    'code:tool_protocol.py': (
        (
            '38abc0836502782982ce67dbd57d5a20e0aa99a23eeb8d373f53de26e2dc9cde',
            'be676bddcc201bb80f307fcc3911f1c39d337887cfab2d541884f98ab4c53d40',
            'd90ac0785f87ce1f8505a20bb49ba456bb2189134f779c4fd823fae512e41837',
        ),
        (
            '7c710b5be15bacad8a88ab481fca5628ba4ef04e8b32af2ead8913b461b5658f',
            '492a5d78ccf0ea4253084e7ca021597bc60b21609ec26236c2c26d75496acd3b',
        ),
    ),
    'code:knowledge/system_profiles.json': (
        (
            '8decc6ddb9115ac2f4d40626d2635229a3f7fc651a7f0645fded13acad18dd53',
            '20645fd1b70266bdbdefdf0bc042f0807e8957778f7974b2de7ccde0687f4d89',
            'e14b7f28d083f7b4e9e8268a062a0ba89a51113e2b5f50ae74825f4c0fcdf505',
            '8a5f19e595671c5a4c60dac11953e543ca53ba7aa6609215dfdb29cce5e26f7f',
            'fb1fa034b0d2ca8aa05c29b761dbe7e06de9eb693a0597df3a73f31a3a69efdd',
            'f65b1b7265348727fa1e390dbcbb3cc098577e1f4d4a8c8dcf3280e0acc4c519',
        ),
        (
            'ae4cf1ce52ea902e42b06187ad735b6b017471e9db02686e4759c9d1501db2d2',
            '5dcc3abd1cd25ab28ea2d603ac63295319e2f8a02c0cf066fd150a23e6866f6c',
            'f8fe7b07db763d18c23a6f47b86bad8c6c5e4e0d0dd38a3eaf7f22c903f06a85',
            '918eda3ad8e9360fccc26af6ba9edac70bce306eef0d9b8a2dab17daa5cac7a7',
        ),
    ),
    'code:knowledge/reviewed_corrections.json': (
        (),
        (
            '38ff87ab53e419ecb607ec9e9a70179a426ff8fda73ab5d05657d8ba05c5852f',
            'b917d9063c5f230b70d38ff6dd4f150bc8cbc1a5da76ca3eb122d79fbe332051',
        ),
    ),
    'code:knowledge/field_aliases.json': (
        (),
        (
            'be62be5156e407e85e7d163bf6c4af261dbed1a847755442f7b7cc9b9af84a41',
            'e0c525e6d67f3d4c5ef2b7a168f4f9e93cc653aa17b28528a00009192ceed6f5',
            '433ebaae45b2a691c28550b95ce95ae41045e7f890ab772e375f388aa9806f96',
            '5e062b74499cb57cbcfd85924c662fb241bcfec81835aafd001c2d5f5ead3b7d',
        ),
    ),
    'code:knowledge/classes.json': (
        (
            '87fff5061f183ff8a479afc794f92b3397cd6303a968d3c1d7f6c0d473e7ee61',
            'e0fc04dce67f455cc246634ca22d2554c9b9dc872d26525e8041380df26a5d3a',
        ),
        (
            'a6cf9e857caaf47b053164dfde2fcc7d7ae70b4b821602b38285da89e93094f7',
            'e2c9c07f95883b5f08ef42fb103811caba29c42a95dd8257dcc15eae1b027a07',
        ),
    ),
    'code:dspy_steps.py': (
        (
            '19efba6c86284b7b6a0c56a181f52d2a24b970b746e6ba0f95a52024af29225b',
            '689f42c1c9acfbe89ea5decd0294425d3220a49df3ecd1a7ab16409c8dbbddb0',
            '20d1013ead677889c35fcd0f8848d06ef33c9fbf75e7c9c3720c77243ae9da0e',
            'd68d6195c361fcdb302e2db12ebdb510731927fdbdc79f3490f64fceda6ca756',
            '644d8782c44f7fffc57c650b3ee9d6969ae465bcc5e524200009fa4576410396',
            'b0c88176be876b6c3681ecebde2b55d00668456708856a73065cf04b3ada7ecb',
        ),
        (
            '644d8782c44f7fffc57c650b3ee9d6969ae465bcc5e524200009fa4576410396',
            'b0c88176be876b6c3681ecebde2b55d00668456708856a73065cf04b3ada7ecb',
            'fec95dd87f08cb710a1af3bf4c99f9cae5c481e4bda140de5a67ba5c7485f302',
            'b8ef536336534d215971eba1f345c5bc0b944bb28d190f18a91a08571500d8cc',
            'a2c4809dc4a64a4e47480ea17fc13c9d36f09b3549762272fd0d6f7dd76a8d5d',
            '19fcafae202c44180272917f3d651d39912b17eab4169fb830171057893531fb',
        ),
    ),
    'code:fixing_trace.py': (
        (
            '98e7644691cf7a2d7dbcdd832aba4daf6184fdfb27c04d1a9ad75d73f5b21f58',
            'e2d8f56858f7ff7d285251a5d9250feb0fa46cb78c8e8616f1d8d7d41fe93174',
            'ee46285e76e306c49baabf42d7adf890cf377d36f0e9c02ed0dc926e07bcb70c',
            '2a727011964d0d54ca8e0e9ca60c7ac9a6dabc888dfad22494f166cae0383814',
            'd296ca202aa8db1adc1f872778ad91d5379132d2fd185e6060d0aba756d044fa',
            '35f7cbb8958fe4ac4e16265b3a82f69500734560c67eb5498f77cc0887fe6db3',
        ),
        (
            '2a727011964d0d54ca8e0e9ca60c7ac9a6dabc888dfad22494f166cae0383814',
            'd296ca202aa8db1adc1f872778ad91d5379132d2fd185e6060d0aba756d044fa',
            '35f7cbb8958fe4ac4e16265b3a82f69500734560c67eb5498f77cc0887fe6db3',
            'f6f7b07b8ce6f057dc3c99b0e23e09670b249b4dc231b9a3cc8d8869597d0e81',
            '352686fb57d964befd8a9a7593b40f83c6edfbc54dbf6b8bc562f32d3ca1e01b',
            'd3f378416bcdb5e0b557d4debe21393da0d7e8a367f2a123612ecf594423df9e',
            '5856caf38c6bc65c1543d8c0adf7ee7bb8f10db0d0794823896211ed1b8b1856',
            'd37dfb3f6f3e488aae07305ba44aac5b323f33180c413663a769d2de81b0f2b3',
            'b4108fbe0e3813138676f9b190075e49282fb1d6e8e603db058d867f873fa77e',
        ),
    ),
    'code:openai_api.py': (
        (
            'c52e10725f28eb6059883b6ad7bc78bc80de58544ebd1153b361e66fd3a1ccab',
            '822036970bec7cca4b8fa42ecb9838fc6dda6a5818667a9c4357e30fa0f928d8',
        ),
        (
            '5b8b00fb4dd5b61ecc4b3da1c15555cee835412fa684f16b5fe60af03c530833',
            'e7f1f991599404b3a36f0797415f43b151980bae1b5507d4d2a1ce7d7f0ad0f1',
        ),
    ),
}


WHOLE_PAGE_READING_VERSION = 2
WHOLE_PAGE_REREAD_REASON = 'Part fabrication/printed properties, spacing/quantity and fastener paths were not requested in v1. Signature fingerprints also invalidate changed dependency semantics; qualified facts cannot silently become exact dimensions.'


def legacy_source_ok(ref, recorded):
    """A source-file hash recorded by a legacy checkpoint is the file as it was in the last commit before
    reading contracts (core/legacy_checkpoints.LAST_SOURCE_HASHES), directly or through this table.
    Never compared with today's files: they keep changing and say nothing about an old reading."""
    from facade_dspy.core.legacy_checkpoints import LAST_SOURCE_HASHES

    last = set(LAST_SOURCE_HASHES.get(ref, ()))
    if recorded in last:
        return True
    upgrade = CHECKPOINT_UPGRADES.get(ref)
    return upgrade is not None and bool(last & set(upgrade[1])) and recorded in set(upgrade[0]) | set(upgrade[1])


def compatible_code(ref, previous, current):
    if previous == current:
        return True
    if ref.startswith('code:'):
        try:
            local = code_path(ref)
        except ValueError:
            local = None
        if local is not None and local.is_file():
            raw = local.read_bytes()
            normalized = raw.replace(b'\r\n', b'\n')
            hashes = {sha256(value).hexdigest() for value in (raw, normalized, normalized.replace(b'\n', b'\r\n'))}
            if previous in hashes and current in hashes:
                return True
    upgrade = CHECKPOINT_UPGRADES.get(ref)
    return upgrade is not None and current in upgrade[1] and (previous in upgrade[0] or previous in upgrade[1])
