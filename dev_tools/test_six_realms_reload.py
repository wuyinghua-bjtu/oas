import importlib
import unittest
from unittest.mock import patch

from tasks.SixRealms import script_task
from tasks.SixRealms.moon_sea import skills, map as moon_map, l101, l102, l103, l104, l105, moon_sea


class SixRealmsReloadTests(unittest.TestCase):
    def test_dependencies_reload_in_inheritance_order(self):
        reload_module = importlib.reload
        with patch('importlib.reload', wraps=reload_module) as reloader:
            reload_module(script_task)
        self.assertEqual([call.args[0] for call in reloader.call_args_list],
                         [skills, moon_map, l101, l102, l103, l104, l105, moon_sea])
        self.assertIs(script_task.MoonSea, moon_sea.MoonSea)
        self.assertIn(skills.MoonSeaSkills, script_task.ScriptTask.__mro__)
        for dependency in (moon_map, l101, l102, l103, l104, l105):
            self.assertIs(dependency.MoonSeaSkills, skills.MoonSeaSkills)


if __name__ == '__main__':
    unittest.main()
