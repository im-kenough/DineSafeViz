  What config.d does

  It doesn't replace your config file. It adds to it.

  - ~/.ssh/config stays your main file. Everything in it still works.
  - ~/.ssh/config.d/ is a folder of small extra files.
  - make dsv-vms writes one file there for the VM, with its address, user, and key.
  - make destroy-dsv-vms deletes that file.

  So the scripts never edit your main config. They only add and remove their own files.
  Your settings stay safe.