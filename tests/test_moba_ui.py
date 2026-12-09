import struct
import unittest
import moba_ui


class NativeTreeAbiTests(unittest.TestCase):
    def test_32_bit_control_buffer_uses_32_bit_offsets_and_unsigned_item(self):
        raw = moba_ui.item_buffer(-123, 0xf1234567, 32)
        self.assertEqual(len(raw), 40)
        self.assertEqual(struct.unpack_from('<I', raw, 4)[0], (-123) & 0xffffffff)
        self.assertEqual(struct.unpack_from('<I', raw, 16)[0], 0xf1234567)
        self.assertEqual(struct.unpack_from('<i', raw, 20)[0], moba_ui.CHARS)

    def test_64_bit_control_pointer_is_not_truncated(self):
        raw = moba_ui.item_buffer(0x123456789, 0x23456789a, 64)
        self.assertEqual(len(raw), 56)
        self.assertEqual(struct.unpack_from('<Q', raw, 8)[0], 0x123456789)
        self.assertEqual(struct.unpack_from('<Q', raw, 24)[0], 0x23456789a)
        self.assertEqual(struct.unpack_from('<i', raw, 32)[0], moba_ui.CHARS)

    def test_exact_folder_identity_never_matches_another_ancestor_or_root_name(self):
        roots = {'user sessions'}
        self.assertTrue(moba_ui.matches_path(('User sessions', 'app'), ('app',), roots))
        self.assertFalse(moba_ui.matches_path(('User sessions', 'Other', 'app'), ('app',), roots))
        self.assertTrue(moba_ui.matches_path(('User sessions', 'Clients', 'Nested', 'app'), ('clients', 'nested', 'app'), roots))
        self.assertTrue(moba_ui.matches_path(('User sessions', r'Clients\Nested', 'app'), ('clients', 'nested', 'app'), roots))
        self.assertFalse(moba_ui.matches_path(('User sessions', 'Other', 'Clients', 'Nested', 'app'), ('clients', 'nested', 'app'), roots))
        self.assertFalse(moba_ui.matches_path(('File browser', 'app'), ('app',), roots))
        self.assertTrue(moba_ui.matches_path(('User sessions', 'server / literal'), ('server / literal',), roots))
        self.assertFalse(moba_ui.matches_path(('User sessions', 'server', 'literal'), ('server / literal',), roots))

    def test_invalid_32_bit_address_cannot_wrap_into_unrelated_memory(self):
        with self.assertRaises(struct.error):
            moba_ui.item_buffer(1, 0x100000000, 32)
